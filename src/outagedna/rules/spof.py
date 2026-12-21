"""Single points of failure (ODNA-S*).

Blast radius: if a service fails, every caller with a hard dependency on it fails too, and
so on upstream. blast(v) is therefore the set of ancestors of v in the hard-edge graph.
Ancestors are used rather than dominators because a hard dependency fails its caller even
when other paths to the caller exist.
"""

import networkx as nx

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.dependencies import Criticality, Fallback
from outagedna.models.findings import Confidence, Evidence, Finding, Pattern, Severity
from outagedna.models.graph import NodeKind, ServiceNode
from outagedna.models.inventory import Origin
from outagedna.rules.base import Rule, RuleConfig


def blast_radius(graph: ServiceGraph, node_id: str) -> list[str]:
    """Services that fail if node_id fails, through hard dependencies. Sorted."""
    return sorted(nx.ancestors(graph.hard_subgraph(), node_id))


def _hard_callers(graph: ServiceGraph, node_id: str) -> list[str]:
    return [
        c for c in graph.callers(node_id) if graph.edge(c, node_id).criticality == Criticality.HARD
    ]


def _user_facing(graph: ServiceGraph, node: ServiceNode, blast: list[str]) -> bool:
    entrypoints = set(graph.entrypoints())
    return node.is_entrypoint or bool(entrypoints & set(blast))


def _on_user_path(graph: ServiceGraph) -> set[str]:
    return graph.reachable_from_entrypoints(hard_only=True)


def _replica_evidence(node: ServiceNode) -> list[Evidence]:
    facts = []
    if node.hpa_min_replicas is not None:
        facts.append(f"HPA minReplicas: {node.hpa_min_replicas}")
    elif node.replicas_origin == Origin.PLATFORM_DEFAULT:
        facts.append("spec.replicas not set (Kubernetes default 1)")
    else:
        facts.append(f"spec.replicas: {node.replicas}")
    # The workload's own source is the most specific reference we hold.
    src = next((s for s in node.sources if s.kind in {"Deployment", "StatefulSet"}), None)
    return [Evidence(fact=f, source=src) for f in facts]


# --- ODNA-S001 ---------------------------------------------------------------------------
def check_single_replica(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    for node in graph.nodes():
        min_r = node.effective_min_replicas
        if node.kind != NodeKind.INTERNAL or min_r is None or min_r > 1:
            continue
        blast = blast_radius(graph, node.id)
        user_facing = _user_facing(graph, node, blast)
        if not blast and not user_facing:
            continue
        callers = _hard_callers(graph, node.id)
        base = Severity.MEDIUM
        severity = base
        escalations = []
        if user_facing:
            severity = severity.raised()
            escalations.append("reaches_entrypoint")
            if len(callers) >= 2:
                severity = severity.raised()
                escalations.append("shared_by_multiple_callers")
        confidence = (
            Confidence.MEDIUM
            if node.replicas_origin == Origin.PLATFORM_DEFAULT and node.hpa_min_replicas is None
            else Confidence.HIGH
        )
        spread = ", ".join(blast) if blast else "none (it is an entrypoint)"
        findings.append(
            Finding(
                rule_id="ODNA-S001",
                pattern=Pattern.SPOF,
                severity=severity,
                base_severity=base,
                escalations=escalations,
                confidence=confidence,
                title=f"Single-replica dependency: {node.id}",
                affected_services=[node.id, *blast],
                explanation=(
                    f"{node.id} runs {min_r} replica at its minimum. "
                    + (
                        f"It is a hard dependency of {', '.join(callers)}. "
                        if callers
                        else "It receives user traffic directly. "
                    )
                    + f"If it is unavailable, failure can spread to: {spread}."
                ),
                evidence=[
                    *_replica_evidence(node),
                    *[Evidence(fact=f"{c} -> {node.id} is a hard dependency") for c in callers],
                ],
                suggested_fixes=[
                    "Run at least 2 replicas (3 to survive a rollout during a failure), or set "
                    "an HPA with minReplicas >= 2.",
                    "Add a PodDisruptionBudget and topology spread or pod anti-affinity.",
                    *(["Give a caller a fallback so its call can become soft."] if callers else []),
                ],
                metrics={"min_replicas": min_r, "blast_radius": len(blast)},
            )
        )
    return findings


def _redundant_user_path_nodes(graph: ServiceGraph) -> list[ServiceNode]:
    on_path = _on_user_path(graph)
    return [
        n
        for n in graph.nodes()
        if n.kind == NodeKind.INTERNAL
        and n.id in on_path
        and n.effective_min_replicas is not None
        and n.effective_min_replicas > 1
    ]


# --- ODNA-S002 ---------------------------------------------------------------------------
def check_no_disruption_budget(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    return [
        Finding(
            rule_id="ODNA-S002",
            pattern=Pattern.SPOF,
            severity=Severity.LOW,
            base_severity=Severity.LOW,
            confidence=Confidence.HIGH,
            title=f"No PodDisruptionBudget for {n.id}",
            affected_services=[n.id],
            explanation=(
                f"{n.id} is on a user path and runs {n.effective_min_replicas} replicas, but no "
                "PodDisruptionBudget selects its pods. A node drain or cluster upgrade can "
                "evict all of them at once."
            ),
            evidence=[
                Evidence(
                    fact="no PodDisruptionBudget matches the pod labels",
                    source=n.sources[0] if n.sources else None,
                )
            ],
            suggested_fixes=[
                f"Add a PodDisruptionBudget (for example minAvailable: 1) for {n.id}."
            ],
        )
        for n in _redundant_user_path_nodes(graph)
        if n.has_pdb is False
    ]


# --- ODNA-S003 ---------------------------------------------------------------------------
def check_no_spread(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    return [
        Finding(
            rule_id="ODNA-S003",
            pattern=Pattern.SPOF,
            severity=Severity.LOW,
            base_severity=Severity.LOW,
            confidence=Confidence.HIGH,
            title=f"Replicas of {n.id} may share one node",
            affected_services=[n.id],
            explanation=(
                f"{n.id} is on a user path and runs {n.effective_min_replicas} replicas, but has "
                "no topologySpreadConstraints or pod anti-affinity. The scheduler may place "
                "every replica on the same node or zone."
            ),
            evidence=[
                Evidence(
                    fact="no topologySpreadConstraints or podAntiAffinity",
                    source=n.sources[0] if n.sources else None,
                )
            ],
            suggested_fixes=[
                "Add topologySpreadConstraints across kubernetes.io/hostname (and zones), or "
                "preferred pod anti-affinity."
            ],
        )
        for n in _redundant_user_path_nodes(graph)
        if n.has_spread is False
    ]


# --- ODNA-S004 ---------------------------------------------------------------------------
def check_external_without_fallback(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    on_path = _on_user_path(graph)
    for node in graph.nodes():
        if node.kind != NodeKind.EXTERNAL:
            continue
        edges = [
            graph.edge(c, node.id)
            for c in graph.callers(node.id)
            if c in on_path
            and graph.edge(c, node.id).criticality == Criticality.HARD
            and graph.edge(c, node.id).fallback == Fallback.NONE
        ]
        if not edges:
            continue
        unbounded = [e for e in edges if e.timeout is None]
        base = Severity.MEDIUM
        severity = base.raised() if unbounded else base
        findings.append(
            Finding(
                rule_id="ODNA-S004",
                pattern=Pattern.SPOF,
                severity=severity,
                base_severity=base,
                escalations=["no_timeout"] if unbounded else [],
                confidence=Confidence.LOW,  # criticality and fallback come from the dependency file
                title=f"External hard dependency without fallback: {node.id}",
                affected_services=[node.id, *sorted(e.source for e in edges)],
                explanation=(
                    f"{', '.join(sorted(e.source for e in edges))} cannot work without "
                    f"{node.id}, which you do not operate, and no fallback is declared."
                    + (" At least one call has no timeout." if unbounded else "")
                ),
                evidence=[
                    Evidence(fact=f"{e.source} -> {node.id}: criticality hard, fallback none")
                    for e in edges
                ],
                suggested_fixes=[
                    "Add a fallback (queue and retry later, cached or degraded response) and "
                    "declare it in dependencies.yaml.",
                    "Keep a short route timeout and outlier detection on the call.",
                ],
            )
        )
    return findings


# --- ODNA-X002 ---------------------------------------------------------------------------
def check_replicas_unknown(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    """Say which services the S rules skipped, instead of skipping them silently."""
    findings = []
    for node in graph.nodes():
        if node.kind != NodeKind.INTERNAL or node.effective_min_replicas is not None:
            continue
        service_src = next((s for s in node.sources if s.kind == "Service"), None)
        if node.workloads:
            reason = (
                f"its Kubernetes Service selects {len(node.workloads)} workloads "
                f"({', '.join(node.workloads)}). Their replicas are not added up because "
                "Istio subset routing can send all traffic to one of them"
            )
            fixes = [
                "Check by hand that every workload that receives traffic runs 2 or more "
                "replicas; OutageDNA does not evaluate subset routing yet.",
            ]
        else:
            reason = "its Kubernetes Service selects no Deployment or StatefulSet"
            fixes = ["Include the workload's manifest, or check the Service selector."]
        findings.append(
            Finding(
                rule_id="ODNA-X002",
                pattern=Pattern.NOT_ANALYSED,
                severity=Severity.INFO,
                base_severity=Severity.INFO,
                confidence=Confidence.LOW,
                title=f"Replica count unknown: {node.id}",
                affected_services=[node.id],
                explanation=(
                    f"The replica count of {node.id} is unknown because {reason}. "
                    "Single-point-of-failure rules were skipped for it rather than guessed."
                ),
                evidence=[
                    Evidence(fact=fact, source=service_src)
                    for fact in (
                        [f"Service selects {w}" for w in node.workloads]
                        or ["Service selects no Deployment or StatefulSet"]
                    )
                ],
                suggested_fixes=fixes,
            )
        )
    return findings


RULES = [
    Rule("ODNA-S001", "Single-replica dependency", check_single_replica),
    Rule("ODNA-S002", "No PodDisruptionBudget", check_no_disruption_budget),
    Rule("ODNA-S003", "No topology spread", check_no_spread),
    Rule("ODNA-S004", "External hard dependency without fallback", check_external_without_fallback),
    Rule("ODNA-X002", "Replica count unknown", check_replicas_unknown),
]
