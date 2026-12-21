"""Missing timeouts and circuit breakers (ODNA-T*) and unanalysed calls (ODNA-X001)."""

from datetime import timedelta

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.findings import Confidence, Evidence, Finding, Pattern, Severity
from outagedna.models.graph import CallEdge
from outagedna.models.inventory import Origin
from outagedna.rules.base import Rule, RuleConfig, user_path_edges


def _dur(value: timedelta | None) -> str:
    if value is None:
        return "none"
    seconds = value.total_seconds()
    return f"{seconds * 1000:g}ms" if seconds < 1 else f"{seconds:g}s"


def _analysable(edge: CallEdge) -> bool:
    return edge.policy_origin != Origin.UNKNOWN


def _route_evidence(edge: CallEdge, fact: str) -> Evidence:
    return Evidence(fact=fact, source=edge.virtual_service)


def _has_explicit_retries(edge: CallEdge) -> bool:
    explicit_mesh = edge.mesh_retries.origin == Origin.EXPLICIT and edge.mesh_retries.attempts > 0
    return explicit_mesh or edge.app_retry_attempts > 0


def _timeout_confidence(edge: CallEdge) -> Confidence:
    # With a VirtualService the absence of a timeout is explicit; without one we rely on
    # Istio's documented default (no timeout), which MeshConfig cannot change.
    return Confidence.HIGH if edge.virtual_service is not None else Confidence.MEDIUM


# --- ODNA-T001 ---------------------------------------------------------------------------
def check_no_route_timeout(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    for e in user_path_edges(graph):
        if not _analysable(e) or e.timeout is not None:
            continue
        base = Severity.MEDIUM
        escalations = []
        severity = base
        if e.app_timeout is not None:
            # The caller is bounded in code, but the mesh does not know it: other clients
            # of the route, and the mesh's own retries until the app gives up, are not.
            severity = severity.lowered()
            escalations.append("app_timeout_set")
        if _has_explicit_retries(e):
            severity = severity.raised()
            escalations.append("call_also_retries")
        where = (
            f"VirtualService for {e.target} sets no route timeout"
            if e.virtual_service
            else f"no VirtualService for {e.target}; Istio's default is no timeout"
        )
        findings.append(
            Finding(
                rule_id="ODNA-T001",
                pattern=Pattern.MISSING_TIMEOUT,
                severity=severity,
                base_severity=base,
                escalations=escalations,
                confidence=_timeout_confidence(e),
                title=f"No timeout on {e.source} -> {e.target}",
                affected_services=[e.source, e.target],
                explanation=(
                    f"{e.source} has a hard dependency on {e.target} on a user path, and the call "
                    "has no route timeout. If the target becomes slow, the caller can hold "
                    "requests and connections until it becomes slow too."
                    + (
                        f" Application code gives up after {_dur(e.app_timeout)} per try "
                        "(appTimeout), which bounds this caller but is invisible to the mesh."
                        if e.app_timeout is not None
                        else ""
                    )
                    + (
                        " Retries on this call can extend the wait."
                        if "call_also_retries" in escalations
                        else ""
                    )
                ),
                evidence=[_route_evidence(e, where)],
                suggested_fixes=[
                    f"Set `timeout` on the VirtualService route for {e.target}, shorter than "
                    f"the timeout {e.source}'s own callers use.",
                ],
                metrics={"tries": e.tries},
            )
        )
    return findings


# --- ODNA-T002 ---------------------------------------------------------------------------
def check_retries_without_per_try_timeout(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    for e in graph.edges():
        r = e.mesh_retries
        if not _analysable(e) or r.origin != Origin.EXPLICIT or r.attempts == 0:
            continue
        if r.per_try_timeout is not None or e.timeout is not None:
            continue
        findings.append(
            Finding(
                rule_id="ODNA-T002",
                pattern=Pattern.MISSING_TIMEOUT,
                severity=Severity.HIGH,
                base_severity=Severity.HIGH,
                confidence=Confidence.HIGH,
                title=f"Retries without any timeout on {e.source} -> {e.target}",
                affected_services=[e.source, e.target],
                explanation=(
                    f"The call retries up to {r.attempts} times, but neither a per-try timeout "
                    "nor a route timeout is set. Each attempt can wait indefinitely on a "
                    "hung target."
                ),
                evidence=[
                    Evidence(
                        fact=f"retries.attempts: {r.attempts}, no perTryTimeout", source=r.source
                    ),
                    _route_evidence(e, "no route timeout"),
                ],
                suggested_fixes=[
                    "Set `retries.perTryTimeout` and a route `timeout` of at least "
                    "perTryTimeout x (attempts + 1).",
                ],
                metrics={"attempts": r.attempts},
            )
        )
    return findings


# --- ODNA-T003 ---------------------------------------------------------------------------
def check_no_outlier_detection(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    for e in user_path_edges(graph):
        if not _analysable(e) or e.has_outlier_detection:
            continue
        target = graph.node(e.target)
        base = Severity.MEDIUM
        severity = base
        escalations = []
        if target.effective_min_replicas is not None and target.effective_min_replicas <= 1:
            severity = base.lowered()
            escalations.append("single_replica_target_lowered")
        fact = (
            f"DestinationRule for {e.target} has no outlierDetection"
            if e.destination_rule
            else f"no DestinationRule for {e.target}"
        )
        findings.append(
            Finding(
                rule_id="ODNA-T003",
                pattern=Pattern.MISSING_CIRCUIT_BREAKER,
                severity=severity,
                base_severity=base,
                escalations=escalations,
                confidence=Confidence.HIGH,
                title=f"No outlier detection for {e.target}",
                affected_services=[e.source, e.target],
                explanation=(
                    f"{e.source} has a hard dependency on {e.target}, but no outlier detection "
                    "is configured, so the mesh keeps sending traffic to failing endpoints "
                    "instead of ejecting them."
                    + (
                        " The target has one replica, so ejection has nothing to fail over to; "
                        "the single replica is the larger risk."
                        if escalations
                        else ""
                    )
                ),
                evidence=[Evidence(fact=fact, source=e.destination_rule)],
                suggested_fixes=[
                    f"Add `trafficPolicy.outlierDetection` to the DestinationRule for {e.target} "
                    "(for example consecutive5xxErrors, interval, baseEjectionTime).",
                ],
            )
        )
    return findings


def _upstream_evidence(edge: CallEdge, budget: timedelta) -> Evidence:
    if edge.timeout is not None and edge.timeout <= budget:
        return _route_evidence(edge, f"{edge.target} route timeout {_dur(edge.timeout)}")
    return Evidence(fact=f"{edge.source} -> {edge.target} appTimeout {_dur(budget)}")


# --- ODNA-T004 ---------------------------------------------------------------------------
def _caller_budget(edge: CallEdge) -> timedelta | None:
    """How long the caller waits for one try: route timeout or appTimeout, the shorter."""
    limits = [t for t in (edge.timeout, edge.app_timeout) if t is not None]
    return min(limits, default=None)


def check_timeout_inversion(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    edges = user_path_edges(graph)
    by_source: dict[str, list[CallEdge]] = {}
    for e in edges:
        by_source.setdefault(e.source, []).append(e)
    for upstream in edges:
        budget = _caller_budget(upstream)
        if not _analysable(upstream) or budget is None:
            continue
        for downstream in by_source.get(upstream.target, []):
            worst = downstream.worst_case_latency
            if not _analysable(downstream) or worst is None or worst <= budget:
                continue
            x, a, b = upstream.source, upstream.target, downstream.target
            findings.append(
                Finding(
                    rule_id="ODNA-T004",
                    pattern=Pattern.MISSING_TIMEOUT,
                    severity=Severity.MEDIUM,
                    base_severity=Severity.MEDIUM,
                    # appTimeout comes only from the dependency file.
                    confidence=(
                        Confidence.HIGH
                        if upstream.timeout is not None and upstream.timeout <= budget
                        else Confidence.MEDIUM
                    ),
                    title=f"Timeout inversion: {x} -> {a} -> {b}",
                    affected_services=[x, a, b],
                    explanation=(
                        f"{x} gives up on {a} after {_dur(budget)}, but {a}'s call to "
                        f"{b} can take up to {_dur(worst)} including retries. {a} and {b} keep "
                        "working on requests nobody is waiting for."
                    ),
                    evidence=[
                        _upstream_evidence(upstream, budget),
                        _route_evidence(downstream, f"{b} worst case {_dur(worst)}"),
                    ],
                    suggested_fixes=[
                        f"Make the {a} -> {b} budget (timeout, or perTryTimeout x tries) shorter "
                        f"than the {x} -> {a} timeout.",
                    ],
                    metrics={
                        "upstream_timeout_s": budget.total_seconds(),
                        "downstream_worst_case_s": worst.total_seconds(),
                    },
                )
            )
    return findings


# --- ODNA-X001 ---------------------------------------------------------------------------
def check_not_analysed(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings = []
    for e in graph.edges():
        if _analysable(e):
            continue
        findings.append(
            Finding(
                rule_id="ODNA-X001",
                pattern=Pattern.NOT_ANALYSED,
                severity=Severity.INFO,
                base_severity=Severity.INFO,
                confidence=Confidence.LOW,
                title=f"Not analysed: {e.source} -> {e.target}",
                affected_services=[e.source, e.target],
                explanation=(
                    "The route policy for this call depends on match conditions that "
                    "OutageDNA does not evaluate yet, so timeout and circuit-breaker rules "
                    "were skipped rather than guessed. " + " ".join(e.notes)
                ),
                evidence=[_route_evidence(e, "VirtualService with match conditions")],
            )
        )
    return findings


RULES = [
    Rule("ODNA-T001", "No route timeout", check_no_route_timeout),
    Rule("ODNA-T002", "Retries without per-try timeout", check_retries_without_per_try_timeout),
    Rule("ODNA-T003", "No outlier detection", check_no_outlier_detection),
    Rule("ODNA-T004", "Timeout inversion", check_timeout_inversion),
    Rule("ODNA-X001", "Not analysed", check_not_analysed),
]
