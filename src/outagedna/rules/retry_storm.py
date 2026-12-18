"""Retry storms (ODNA-R*).

Worst-case amplification: one user request entering at an entrypoint can become up to
amp(v) requests to service v, where

    amp(entrypoint) = 1
    amp(v) = max over hard calls u -> v of amp(u) x tries(u -> v)

tries(u -> v) = (1 + mesh retries) x (1 + application retries). The pass runs once over
the hard-call graph in topological order, with a back-pointer per service so a finding can
show the path that produced the maximum. Services inside cycles are left out of the pass
and reported by ODNA-R004. This is a bound under the stated retry conditions, not a
prediction of real traffic.
"""

from dataclasses import dataclass
from itertools import pairwise

import networkx as nx

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.findings import Confidence, Evidence, Finding, Pattern, Severity
from outagedna.models.graph import CallEdge, NodeKind
from outagedna.models.inventory import Origin
from outagedna.rules.base import Rule, RuleConfig, user_path_edges


@dataclass(frozen=True)
class Amplification:
    target: str
    value: int
    path: tuple[str, ...]  # entrypoint ... target


def _explicit_retries(edge: CallEdge) -> bool:
    mesh = edge.mesh_retries.origin == Origin.EXPLICIT and edge.mesh_retries.attempts > 0
    return mesh or edge.app_retry_attempts > 0


def _cycle_nodes(graph: ServiceGraph) -> set[str]:
    return {n for comp in graph.cycles() for n in comp}


def worst_case_amplification(graph: ServiceGraph) -> dict[str, Amplification]:
    """Maximum amplification per service over all entrypoints. Deterministic."""
    hard = graph.hard_subgraph()
    skip = _cycle_nodes(graph)
    dag = nx.subgraph_view(hard, filter_node=lambda n: n not in skip)
    order = list(nx.lexicographical_topological_sort(dag))
    best: dict[str, Amplification] = {}
    for entry in graph.entrypoints():
        if entry in skip:
            continue
        amp: dict[str, int] = {entry: 1}
        back: dict[str, str] = {}
        for node in order:
            if node not in amp:
                continue
            for succ in sorted(dag.successors(node)):
                value = amp[node] * graph.edge(node, succ).tries
                if value > amp.get(succ, 0):
                    amp[succ] = value
                    back[succ] = node
        for node, value in amp.items():
            path = [node]
            while path[-1] in back:
                path.append(back[path[-1]])
            candidate = Amplification(node, value, tuple(reversed(path)))
            current = best.get(node)
            if current is None or (candidate.value, candidate.path) > (current.value, current.path):
                best[node] = candidate
    return best


def _path_edges(graph: ServiceGraph, path: tuple[str, ...]) -> list[CallEdge]:
    return [graph.edge(a, b) for a, b in pairwise(path)]


def _hop(edge: CallEdge) -> str:
    parts = [f"{1 + edge.mesh_retries.attempts} mesh"]
    if edge.mesh_retries.origin != Origin.EXPLICIT:
        parts[0] += " (Istio default)"
    if edge.app_retry_attempts:
        parts.append(f"{1 + edge.app_retry_attempts} app")
    return f"{edge.target} ({edge.tries} tries: {' x '.join(parts)})"


# --- ODNA-R001 ---------------------------------------------------------------------------
def check_amplification(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    for target, a in sorted(worst_case_amplification(graph).items()):
        if a.value < config.amplification_medium:
            continue
        base = Severity.HIGH if a.value >= config.amplification_high else Severity.MEDIUM
        severity = base
        escalations = []
        node = graph.node(target)
        if node.kind == NodeKind.INTERNAL and node.effective_min_replicas == 1:
            severity = severity.raised()
            escalations.append("target_single_replica")
        edges = _path_edges(graph, a.path)
        all_explicit = all(e.mesh_retries.origin == Origin.EXPLICIT for e in edges)
        conditions = sorted({e.mesh_retries.retry_on for e in edges if e.mesh_retries.attempts})
        findings.append(
            Finding(
                rule_id="ODNA-R001",
                pattern=Pattern.RETRY_STORM,
                severity=severity,
                base_severity=base,
                escalations=escalations,
                confidence=Confidence.HIGH if all_explicit else Confidence.MEDIUM,
                title=f"Retry amplification {a.value}x to {target}",
                affected_services=list(a.path),
                explanation=(
                    f"In the worst case one request entering at {a.path[0]} can become "
                    f"{a.value} requests to {target}, because retries multiply at each layer: "
                    + " -> ".join([a.path[0], *(_hop(e) for e in edges)])
                    + ". Mesh retries apply only under their retry conditions: "
                    + "; ".join(conditions)
                    + ". Static analysis cannot tell whether this load overwhelms the target; "
                    "that depends on traffic volume."
                ),
                evidence=[
                    Evidence(
                        fact=(
                            f"{e.source} -> {e.target}: retries.attempts "
                            f"{e.mesh_retries.attempts}"
                            + ("" if e.mesh_retries.origin == Origin.EXPLICIT else " (default)")
                            + (
                                f", appRetries {e.app_retry_attempts}"
                                if e.app_retry_attempts
                                else ""
                            )
                        ),
                        source=e.mesh_retries.source,
                    )
                    for e in edges
                ],
                suggested_fixes=[
                    "Retry at one layer only, ideally the call closest to the failing dependency; "
                    "set `retries.attempts: 0` on the other routes (this also disables Istio's "
                    "default of 2).",
                    "Set `connectionPool.http.maxRetries` on DestinationRules as a retry budget.",
                    "Add outlier detection so failing endpoints are ejected instead of retried.",
                ],
                metrics={
                    "amplification": a.value,
                    "threshold_medium": config.amplification_medium,
                    "threshold_high": config.amplification_high,
                    "path_tries": [e.tries for e in edges],
                },
            )
        )
    return findings


# --- ODNA-R002 ---------------------------------------------------------------------------
def check_layered_retries(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    """Consecutive user-path calls that both retry, below the R001 threshold."""
    amps = worst_case_amplification(graph)
    edges = [e for e in user_path_edges(graph) if _explicit_retries(e)]
    by_source: dict[str, list[CallEdge]] = {}
    for e in edges:
        by_source.setdefault(e.source, []).append(e)
    findings = []
    for up in edges:
        for down in by_source.get(up.target, []):
            amp = amps.get(down.target)
            if amp is not None and amp.value >= config.amplification_medium:
                continue  # ODNA-R001 reports this path with the full calculation
            x, a, b = up.source, up.target, down.target
            findings.append(
                Finding(
                    rule_id="ODNA-R002",
                    pattern=Pattern.RETRY_STORM,
                    severity=Severity.MEDIUM,
                    base_severity=Severity.MEDIUM,
                    confidence=Confidence.HIGH,
                    title=f"Retries at two layers: {x} -> {a} -> {b}",
                    affected_services=[x, a, b],
                    explanation=(
                        f"Both {x} -> {a} ({up.tries} tries) and {a} -> {b} ({down.tries} tries) "
                        f"retry, so one request from {x} can reach {b} up to "
                        f"{up.tries * down.tries} times. Layered retries multiply as the call "
                        "graph grows."
                    ),
                    evidence=[
                        Evidence(
                            fact=f"{up.source} -> {up.target} retries",
                            source=up.mesh_retries.source,
                        ),
                        Evidence(
                            fact=f"{down.source} -> {down.target} retries",
                            source=down.mesh_retries.source,
                        ),
                    ],
                    suggested_fixes=["Keep retries on one of the two calls only."],
                    metrics={"tries": [up.tries, down.tries]},
                )
            )
    return findings


# --- ODNA-R003 ---------------------------------------------------------------------------
def check_retries_without_budget(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    amps = worst_case_amplification(graph)
    storm_edges = {
        (p, q)
        for a in amps.values()
        if a.value >= config.amplification_medium
        for p, q in pairwise(a.path)
    }
    findings = []
    for e in graph.edges():
        r = e.mesh_retries
        if r.origin != Origin.EXPLICIT or r.attempts == 0:
            continue
        if e.max_retries_origin == Origin.EXPLICIT or e.has_outlier_detection:
            continue
        in_storm = (e.source, e.target) in storm_edges
        base = Severity.MEDIUM
        findings.append(
            Finding(
                rule_id="ODNA-R003",
                pattern=Pattern.RETRY_STORM,
                severity=base.raised() if in_storm else base,
                base_severity=base,
                escalations=["on_amplification_path"] if in_storm else [],
                confidence=Confidence.HIGH,
                title=f"Retries without a budget: {e.source} -> {e.target}",
                affected_services=[e.source, e.target],
                explanation=(
                    f"The call retries up to {r.attempts} times, but there is no retry budget "
                    "(connectionPool.http.maxRetries defaults to 2^32-1) and no outlier "
                    "detection, so retries keep flowing to a failing target."
                ),
                evidence=[
                    Evidence(fact=f"retries.attempts: {r.attempts}", source=r.source),
                    Evidence(
                        fact="no maxRetries and no outlierDetection",
                        source=e.destination_rule,
                    ),
                ],
                suggested_fixes=[
                    f"Add a DestinationRule for {e.target} with connectionPool.http.maxRetries "
                    "and outlierDetection.",
                ],
            )
        )
    return findings


# --- ODNA-R004 ---------------------------------------------------------------------------
def check_retries_in_cycle(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    for comp in graph.cycles():
        members = set(comp)
        retrying = [
            e for e in graph.edges() if e.source in members and e.target in members and e.tries > 1
        ]
        if not retrying:
            continue
        findings.append(
            Finding(
                rule_id="ODNA-R004",
                pattern=Pattern.RETRY_STORM,
                severity=Severity.HIGH,
                base_severity=Severity.HIGH,
                confidence=(
                    Confidence.HIGH
                    if all(e.mesh_retries.origin == Origin.EXPLICIT for e in retrying)
                    else Confidence.MEDIUM
                ),
                title=f"Retries inside a call cycle: {', '.join(comp)}",
                affected_services=comp,
                explanation=(
                    "These services call each other in a loop and at least one call in the "
                    "loop retries. Amplification inside a cycle has no static bound, so it is "
                    "reported as unbounded and left out of ODNA-R001."
                ),
                evidence=[
                    Evidence(
                        fact=f"{e.source} -> {e.target}: {e.tries} tries",
                        source=e.mesh_retries.source,
                    )
                    for e in retrying
                ],
                suggested_fixes=[
                    "Break the cycle, or disable retries on the calls inside it "
                    "(`retries.attempts: 0`).",
                ],
            )
        )
    return findings


RULES = [
    Rule("ODNA-R001", "Retry amplification", check_amplification),
    Rule("ODNA-R002", "Layered retries", check_layered_retries),
    Rule("ODNA-R003", "Retries without a budget", check_retries_without_budget),
    Rule("ODNA-R004", "Retries inside a cycle", check_retries_in_cycle),
]
