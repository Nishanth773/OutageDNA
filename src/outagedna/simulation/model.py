"""Deterministic failure-scenario model (evidence level: simulated).

One service is made to fail and the model counts, per request entering at each
entrypoint, how many requests reach every service and how long the entrypoint takes to
return an error. It is arithmetic over the service graph under the assumptions in
ASSUMPTIONS. It is not a traffic prediction and not a measurement.
"""

import math
from dataclasses import dataclass
from enum import StrEnum

import networkx as nx

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.dependencies import Criticality
from outagedna.models.graph import CallEdge
from outagedna.models.inventory import Origin

ASSUMPTIONS = (
    "Each entrypoint receives 1 request; loads are relative to the healthy baseline.",
    "Every service makes each of its calls once per request it receives, even after an "
    "earlier call failed (call order is unknown).",
    "A fast failure is an HTTP error status (503 unless chosen otherwise), and every service "
    "that fails because of it answers its callers with the same status.",
    "A mesh retry policy retries a fast failure only if its retryOn covers that status "
    "(5xx, gateway-error, retriable-4xx or the code itself). Istio's mesh-wide default "
    "names retriable-status-codes but lists no codes, so it does not retry HTTP errors. "
    "For hangs, every retry policy is assumed to retry (worst case).",
    "A service fails a request when any hard call fails after its retries; soft calls fall "
    "back and do not fail the caller.",
    "Retry backoff, connection pools, circuit breaking, outlier detection and queueing are "
    "not modelled.",
    "A caller waits for its slow or failing calls one after another (worst case for "
    "time). Soft calls fail over to their fallback only after they fail, so a hanging soft "
    "call still delays the caller.",
    "A slow call that exceeds perTryTimeout, the route timeout or appTimeout counts as failed "
    "for the caller.",
    "appTimeout bounds each application try, all of its mesh tries included; when the "
    "application gives up, the mesh is assumed to stop that try's retries.",
)


class FailureMode(StrEnum):
    ERROR = "error"  # the service fails fast (connection refused, immediate 5xx)
    HANG = "hang"  # the service accepts requests and never answers


@dataclass(frozen=True)
class CallOutcome:
    attempts: int  # requests sent to the target per request the caller makes
    seconds: float  # how long the call takes to fail; math.inf when unbounded


@dataclass(frozen=True)
class EntryOutcome:
    fails: bool  # the user request fails
    seconds: float  # extra time before the entrypoint answers; math.inf when unbounded


@dataclass(frozen=True)
class ServiceLoad:
    service: str
    baseline: float
    under_failure: float

    @property
    def multiplier(self) -> float:
        return self.under_failure / self.baseline if self.baseline else 0.0


@dataclass(frozen=True)
class ScenarioResult:
    failed_service: str
    mode: FailureMode
    failing: frozenset[str]  # services whose requests fail, including failed_service
    loads: tuple[ServiceLoad, ...]  # sorted by service id
    entrypoints: dict[str, EntryOutcome]  # every entrypoint outside cycles
    excluded: tuple[str, ...]  # services in call cycles, left out of the model
    uses_defaults: bool  # an edge on a failing call relied on an Istio default
    uncertain_policy: bool  # an edge on a failing call has an uncertain route policy
    status: int | None = None  # HTTP status of a fast failure; None for hangs

    def load(self, service: str) -> ServiceLoad | None:
        return next((x for x in self.loads if x.service == service), None)

    def peak(self) -> ServiceLoad | None:
        """The service whose load grows most, ties broken by service id."""
        grown = [x for x in self.loads if x.multiplier > 1]
        return max(grown, key=lambda x: (x.multiplier, x.service), default=None)


def retries_status(retry_on: str, status: int) -> bool:
    """Whether an Envoy/Istio `retryOn` value retries an HTTP response with `status`.

    Per Envoy's router filter docs (x-envoy-retry-on): `5xx` covers any 5xx response,
    `gateway-error` covers 502, 503 and 504, `retriable-4xx` covers 409, and
    `retriable-status-codes` covers only the codes listed in the policy. Istio turns a
    numeric code in `retryOn` into such a listed code. `connect-failure`, `refused-stream`
    and `reset` apply only when no response arrives, and `unavailable` and `cancelled` are
    gRPC statuses, so none of them retries a plain HTTP error response.
    """
    for token in (t.strip().lower() for t in retry_on.split(",")):
        if token == "5xx" and 500 <= status <= 599:
            return True
        if token == "gateway-error" and status in (502, 503, 504):
            return True
        if token == "retriable-4xx" and status == 409:
            return True
        if token.isdigit() and int(token) == status:
            return True
    return False


def failing_call(edge: CallEdge, callee_seconds: float, status: int | None = None) -> CallOutcome:
    """Attempts and duration of a call whose target fails after `callee_seconds`.

    `status` is the HTTP error a fast failure answers with; mesh retries are counted only
    if the edge's retryOn covers it. With `status` None (a hang), every retry is counted.
    Mesh tries are cut short by perTryTimeout and, together, by the route timeout.
    Istio's perTryTimeout defaults to the route timeout, so with only a route timeout and
    a callee that never answers, the first try uses up the whole timeout. An appTimeout
    caps each application try the same way the route timeout caps the mesh tries.
    """
    route = edge.timeout.total_seconds() if edge.timeout is not None else math.inf
    if edge.app_timeout is not None:
        route = min(route, edge.app_timeout.total_seconds())
    per_try = edge.mesh_retries.per_try_timeout
    try_seconds = min(callee_seconds, per_try.total_seconds() if per_try else route)
    retried = status is None or retries_status(edge.mesh_retries.retry_on, status)
    mesh_tries = 1 + edge.mesh_retries.attempts if retried else 1
    if try_seconds > 0 and not math.isinf(route):
        mesh_tries = min(mesh_tries, max(1, math.ceil(route / try_seconds)))
    mesh_seconds = min(route, mesh_tries * try_seconds) if try_seconds else 0.0
    app_tries = 1 + edge.app_retry_attempts
    return CallOutcome(attempts=mesh_tries * app_tries, seconds=app_tries * mesh_seconds)


def _call_limit(edge: CallEdge) -> float:
    """Longest a caller waits for one try before giving up on it."""
    limits = [math.inf]
    if edge.mesh_retries.per_try_timeout is not None:
        limits.append(edge.mesh_retries.per_try_timeout.total_seconds())
    if edge.timeout is not None:
        limits.append(edge.timeout.total_seconds())
    if edge.app_timeout is not None:
        limits.append(edge.app_timeout.total_seconds())
    return min(limits)


def _cycle_nodes(graph: ServiceGraph) -> set[str]:
    return {n for comp in graph.cycles() for n in comp}


def simulate(
    graph: ServiceGraph,
    failed: str,
    mode: FailureMode,
    entrypoints: list[str] | None = None,
    status: int = 503,
) -> ScenarioResult:
    """Fail `failed` in `mode`. `entrypoints` limits which entrypoints receive traffic.

    `status` is the HTTP error a fast failure (mode ERROR) answers with.
    """
    fast_status = status if mode == FailureMode.ERROR else None
    entries = graph.entrypoints() if entrypoints is None else entrypoints
    excluded = _cycle_nodes(graph)
    dag = nx.subgraph_view(graph.nx, filter_node=lambda n: n not in excluded)
    order = list(nx.lexicographical_topological_sort(dag))

    # Failure and delay, from the leaves up.
    fails: set[str] = set()
    seconds: dict[str, float] = {}  # services that answer late or never; absent means on time
    outcomes: dict[tuple[str, str], CallOutcome] = {}
    if failed in dag:
        fails.add(failed)
        seconds[failed] = math.inf if mode == FailureMode.HANG else 0.0
    for node in reversed(order):
        if node == failed:
            continue
        waited = 0.0
        for succ in sorted(dag.successors(node)):
            if succ not in seconds:
                continue
            edge = graph.edge(node, succ)
            late = seconds[succ]
            if succ in fails or late > _call_limit(edge):
                outcome = failing_call(edge, late, fast_status)
                outcomes[node, succ] = outcome
                if edge.criticality == Criticality.HARD:
                    fails.add(node)
            else:  # slow but answers within the call's timeouts
                outcome = CallOutcome(attempts=1, seconds=late)
            waited += outcome.seconds
        if node in fails or waited > 0:
            seconds[node] = waited

    # Load, from the entrypoints down.
    def loads(with_failure: bool) -> dict[str, float]:
        load = {n: 0.0 for n in order}
        for entry in entries:
            if entry in load:
                load[entry] += 1.0
        for node in order:
            for succ in sorted(dag.successors(node)):
                outcome = outcomes.get((node, succ)) if with_failure else None
                load[succ] += load[node] * (outcome.attempts if outcome else 1)
        return load

    baseline, under = loads(False), loads(True)
    used = [graph.edge(*key) for key in outcomes]
    return ScenarioResult(
        failed_service=failed,
        mode=mode,
        failing=frozenset(fails),
        loads=tuple(ServiceLoad(n, baseline[n], under[n]) for n in sorted(order)),
        entrypoints={
            e: EntryOutcome(fails=e in fails, seconds=seconds.get(e, 0.0))
            for e in entries
            if e in order
        },
        excluded=tuple(sorted(excluded)),
        uses_defaults=any(
            e.mesh_retries.origin != Origin.EXPLICIT or e.timeout_origin != Origin.EXPLICIT
            for e in used
        ),
        uncertain_policy=any(e.policy_origin == Origin.UNKNOWN for e in used),
        status=fast_status,
    )


def scenarios(graph: ServiceGraph, status: int = 503) -> list[ScenarioResult]:
    """Every non-entrypoint service outside cycles, failed in each mode, in a stable order."""
    excluded = _cycle_nodes(graph)
    targets = [n.id for n in graph.nodes() if not n.is_entrypoint and n.id not in excluded]
    return [simulate(graph, t, mode, status=status) for t in targets for mode in FailureMode]
