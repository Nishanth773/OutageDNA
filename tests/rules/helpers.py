"""Build tiny ServiceGraphs in code for table-driven rule tests."""

from datetime import timedelta

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.dependencies import Criticality, Fallback
from outagedna.models.graph import CallEdge, EdgeRetry, NodeKind, ServiceNode
from outagedna.models.inventory import Origin
from outagedna.models.source import SourceRef

VS = SourceRef(file="vs.yaml", line=1)
DR = SourceRef(file="dr.yaml", line=1)


def node(
    name: str, replicas: int | None = 3, entry: bool = False, external: bool = False
) -> ServiceNode:
    return ServiceNode(
        id=name,
        name=name,
        namespace=None if external else "t",
        kind=NodeKind.EXTERNAL if external else NodeKind.INTERNAL,
        is_entrypoint=entry,
        replicas=replicas,
        replicas_origin=Origin.EXPLICIT,
    )


def edge(
    source: str,
    target: str,
    *,
    timeout: float | None = 2.0,
    attempts: int = 0,
    per_try: float | None = None,
    retry_origin: Origin = Origin.EXPLICIT,
    app: int = 0,
    outlier: bool = True,
    hard: bool = True,
    vs: bool = True,
    policy: Origin = Origin.EXPLICIT,
    retry_on: str = "5xx",
    app_timeout: float | None = None,
) -> CallEdge:
    return CallEdge(
        source=source,
        target=target,
        criticality=Criticality.HARD if hard else Criticality.SOFT,
        fallback=Fallback.NONE if hard else Fallback.CACHED,
        app_retry_attempts=app,
        app_timeout=None if app_timeout is None else timedelta(seconds=app_timeout),
        mesh_retries=EdgeRetry(
            attempts=attempts,
            per_try_timeout=None if per_try is None else timedelta(seconds=per_try),
            retry_on=retry_on,
            origin=retry_origin,
            source=VS if retry_origin == Origin.EXPLICIT else None,
        ),
        timeout=None if timeout is None else timedelta(seconds=timeout),
        timeout_origin=Origin.EXPLICIT if timeout is not None else Origin.PLATFORM_DEFAULT,
        has_outlier_detection=outlier,
        max_retries=10,
        max_retries_origin=Origin.EXPLICIT,
        policy_origin=policy,
        virtual_service=VS if vs else None,
        destination_rule=DR,
    )


def graph(edges: list[CallEdge], **node_overrides: ServiceNode) -> ServiceGraph:
    """Graph with an entrypoint 'a' and a 3-replica node for every other name used."""
    g = ServiceGraph()
    names = sorted({n for e in edges for n in (e.source, e.target)} | {"a"})
    for name in names:
        g.add_node(node_overrides.get(name) or node(name, entry=(name == "a")))
    for e in edges:
        g.add_edge(e)
    return g
