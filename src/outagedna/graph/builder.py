"""Build a ServiceGraph from an Inventory.

For every declared call A -> B, the edge records the resilience policy that A's sidecar
applies when calling B: the VirtualService route for B's host (or Istio's defaults) and
the DestinationRule for B's host. Each value records whether it was explicit, a
documented platform default, or unknown.
"""

from outagedna.graph.service_graph import ServiceGraph
from outagedna.ingest import istio_defaults
from outagedna.ingest.hosts import HostResolver, external_id, internal_id
from outagedna.models.dependencies import Call, DeclaredService
from outagedna.models.graph import CallEdge, EdgeRetry, NodeKind, ServiceNode
from outagedna.models.inventory import (
    DestinationRuleDef,
    HttpRoute,
    Inventory,
    Origin,
    ServiceDef,
    VirtualServiceDef,
    Workload,
)

_MESH_DEFAULT_RETRY = EdgeRetry(
    attempts=istio_defaults.MESH_DEFAULT_RETRY_ATTEMPTS,
    per_try_timeout=None,
    retry_on=istio_defaults.MESH_DEFAULT_RETRY_ON,
    origin=Origin.PLATFORM_DEFAULT,
)


def _selects(selector: dict[str, str], labels: dict[str, str]) -> bool:
    return bool(selector) and all(labels.get(k) == v for k, v in selector.items())


def _resolver(inv: Inventory) -> HostResolver:
    return HostResolver(
        internal=frozenset(internal_id(s.namespace, s.name) for s in inv.services),
        externals={e.host.lower(): external_id(e.name) for e in inv.dependencies.spec.externals},
    )


def _internal_node(inv: Inventory, declared: DeclaredService, entrypoints: set[str]) -> ServiceNode:
    ns = declared.namespace or inv.dependencies.spec.default_namespace
    node_id = internal_id(ns, declared.name)
    service: ServiceDef | None = next(
        (s for s in inv.services if s.namespace == ns and s.name == declared.name), None
    )
    workloads: list[Workload] = []
    if service is not None:
        workloads = [
            w
            for w in inv.workloads
            if w.namespace == ns and _selects(service.selector, w.pod_labels)
        ]
    if len(workloads) != 1:
        # None found, or ambiguous: replica facts are unknown (ingest already warned).
        # Several workloads are not summed: Istio subset routing can send all traffic to
        # one of them (the usual versioned-Deployment pattern), so a sum could hide a SPOF.
        return ServiceNode(
            id=node_id,
            name=declared.name,
            namespace=ns,
            kind=NodeKind.INTERNAL,
            is_entrypoint=declared.name in entrypoints,
            workloads=sorted(f"{w.kind}/{w.name}" for w in workloads),
            sources=[service.source, *(w.source for w in workloads)] if service else [],
        )
    w = workloads[0]
    hpa = next(
        (
            a
            for a in inv.autoscalers
            if a.namespace == ns and a.target_kind == w.kind and a.target_name == w.name
        ),
        None,
    )
    pdb = next(
        (
            p
            for p in inv.disruption_budgets
            if p.namespace == ns and _selects(p.match_labels, w.pod_labels)
        ),
        None,
    )
    sources = [s for s in (service.source if service else None, w.source) if s is not None]
    if hpa is not None:
        sources.append(hpa.source)
    if pdb is not None:
        sources.append(pdb.source)
    return ServiceNode(
        id=node_id,
        name=declared.name,
        namespace=ns,
        kind=NodeKind.INTERNAL,
        is_entrypoint=declared.name in entrypoints,
        replicas=w.replicas,
        replicas_origin=w.replicas_origin,
        hpa_min_replicas=hpa.min_replicas if hpa else None,
        has_pdb=pdb is not None,
        has_spread=w.has_spread,
        workloads=[f"{w.kind}/{w.name}"],
        sources=sources,
    )


def _virtual_service_for(
    target: str, inv: Inventory, resolver: HostResolver
) -> VirtualServiceDef | None:
    """The first mesh VirtualService (by file order) whose hosts resolve to target."""
    for vs in sorted(inv.virtual_services, key=lambda v: (v.source.file, v.source.line)):
        if vs.applies_to_mesh and any(
            resolver.resolve(h, vs.namespace) == target for h in vs.hosts
        ):
            return vs
    return None


def _destination_rule_for(
    target: str, inv: Inventory, resolver: HostResolver
) -> DestinationRuleDef | None:
    for dr in sorted(inv.destination_rules, key=lambda d: (d.source.file, d.source.line)):
        if resolver.resolve(dr.host, dr.namespace) == target:
            return dr
    return None


def _route_policy(vs: VirtualServiceDef | None) -> tuple[HttpRoute | None, Origin, list[str]]:
    """Pick the route a plain request takes and how certain that choice is."""
    if vs is None:
        return None, Origin.PLATFORM_DEFAULT, []
    notes: list[str] = []
    catch_all = next((r for r in vs.http if not r.has_match), None)
    matched_before = any(r.has_match for r in vs.http[: catch_all.index if catch_all else None])
    if catch_all is None:
        notes.append(f"every route of {vs.namespace}/{vs.name} has match conditions")
        return None, Origin.UNKNOWN, notes
    if matched_before:
        notes.append(f"{vs.namespace}/{vs.name} has match routes before the default route")
        return catch_all, Origin.UNKNOWN, notes
    return catch_all, Origin.EXPLICIT, notes


def _edge(
    inv: Inventory,
    resolver: HostResolver,
    source_id: str,
    target_id: str,
    call: Call,
) -> CallEdge:
    vs = _virtual_service_for(target_id, inv, resolver)
    route, route_origin, notes = _route_policy(vs)
    if route is not None and route.retries is not None:
        r = route.retries
        mesh_retries = EdgeRetry(
            attempts=r.attempts,
            per_try_timeout=r.per_try_timeout,
            retry_on=r.retry_on,
            origin=Origin.EXPLICIT,
            source=r.source,
        )
    else:
        mesh_retries = _MESH_DEFAULT_RETRY
    timeout = route.timeout if route is not None else None
    timeout_origin = Origin.EXPLICIT if timeout is not None else Origin.PLATFORM_DEFAULT
    dr = _destination_rule_for(target_id, inv, resolver)
    if dr is not None and dr.max_retries is not None:
        max_retries, max_retries_origin = dr.max_retries, Origin.EXPLICIT
    else:
        max_retries, max_retries_origin = (
            istio_defaults.DEFAULT_MAX_RETRIES,
            Origin.PLATFORM_DEFAULT,
        )
    return CallEdge(
        source=source_id,
        target=target_id,
        criticality=call.criticality,
        fallback=call.fallback,
        app_retry_attempts=call.app_retries.attempts if call.app_retries else 0,
        app_timeout=call.app_timeout,
        mesh_retries=mesh_retries,
        timeout=timeout,
        timeout_origin=timeout_origin,
        has_outlier_detection=bool(dr and dr.has_outlier_detection),
        max_retries=max_retries,
        max_retries_origin=max_retries_origin,
        policy_origin=route_origin,
        virtual_service=vs.source if vs else None,
        destination_rule=dr.source if dr else None,
        notes=notes,
    )


def build_graph(inv: Inventory) -> ServiceGraph:
    spec = inv.dependencies.spec
    entrypoints = set(spec.entrypoints)
    graph = ServiceGraph()
    ids: dict[str, str] = {}
    for declared in inv.dependencies.internal_services():
        node = _internal_node(inv, declared, entrypoints)
        graph.add_node(node)
        ids[declared.name] = node.id
    for ext in spec.externals:
        node = ServiceNode(
            id=external_id(ext.name), name=ext.name, namespace=None, kind=NodeKind.EXTERNAL
        )
        graph.add_node(node)
        ids[ext.name] = node.id
    resolver = _resolver(inv)
    for declared in spec.services:
        for call in declared.calls:
            graph.add_edge(_edge(inv, resolver, ids[declared.name], ids[call.target], call))
    return graph
