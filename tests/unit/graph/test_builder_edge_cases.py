"""Builder behaviour on small hand-written inputs."""

from pathlib import Path

from outagedna.graph.builder import build_graph
from outagedna.ingest.build import build_inventory
from outagedna.models.inventory import Origin

DEPS = """\
apiVersion: outagedna.io/v1alpha1
kind: ServiceDependencies
metadata: {name: t}
spec:
  defaultNamespace: shop
  entrypoints: [a]
  services:
    - name: a
      calls: [{target: b}]
    - name: b
      calls: [{target: a}]
"""


def _svc(name: str, replicas: int | None = 2) -> str:
    rep = f"  replicas: {replicas}\n" if replicas is not None else ""
    return (
        f"apiVersion: apps/v1\nkind: Deployment\nmetadata: {{name: {name}, namespace: shop}}\n"
        f"spec:\n{rep}  template:\n    metadata:\n      labels: {{app: {name}}}\n---\n"
        f"apiVersion: v1\nkind: Service\nmetadata: {{name: {name}, namespace: shop}}\n"
        f"spec:\n  selector: {{app: {name}}}\n---\n"
    )


def _build(tmp_path: Path, write, manifests: str):
    write("deps.yaml", DEPS)
    write("m/all.yaml", manifests)
    inv = build_inventory([tmp_path / "m"], tmp_path / "deps.yaml", base=tmp_path)
    return build_graph(inv)


def test_cycle_is_reported(tmp_path: Path, write) -> None:
    g = _build(tmp_path, write, _svc("a") + _svc("b"))
    assert g.cycles() == [["shop/a", "shop/b"]]


def test_match_routes_make_policy_uncertain(tmp_path: Path, write) -> None:
    vs = (
        "apiVersion: networking.istio.io/v1\nkind: VirtualService\n"
        "metadata: {name: b, namespace: shop}\n"
        "spec:\n  hosts: [b.shop.svc.cluster.local]\n  http:\n"
        "    - match: [{headers: {x-beta: {exact: '1'}}}]\n"
        "      route: [{destination: {host: b}}]\n"
        "      retries: {attempts: 5}\n"
        "    - route: [{destination: {host: b}}]\n"
        "      timeout: 2s\n"
        "      retries: {attempts: 1}\n"
    )
    g = _build(tmp_path, write, _svc("a") + _svc("b") + vs)
    edge = g.edge("shop/a", "shop/b")
    assert edge.policy_origin == Origin.UNKNOWN
    assert edge.mesh_retries.attempts == 1  # the default route is still recorded
    assert edge.notes and "match routes" in edge.notes[0]


def test_only_match_routes_falls_back_to_defaults_and_unknown(tmp_path: Path, write) -> None:
    vs = (
        "apiVersion: networking.istio.io/v1\nkind: VirtualService\n"
        "metadata: {name: b, namespace: shop}\n"
        "spec:\n  hosts: [b]\n  http:\n"
        "    - match: [{uri: {prefix: /v2}}]\n"
        "      route: [{destination: {host: b}}]\n"
    )
    g = _build(tmp_path, write, _svc("a") + _svc("b") + vs)
    edge = g.edge("shop/a", "shop/b")
    assert edge.policy_origin == Origin.UNKNOWN
    assert edge.mesh_retries.origin == Origin.PLATFORM_DEFAULT


def test_gateway_only_virtual_service_is_ignored(tmp_path: Path, write) -> None:
    vs = (
        "apiVersion: networking.istio.io/v1\nkind: VirtualService\n"
        "metadata: {name: b, namespace: shop}\n"
        "spec:\n  hosts: [b]\n  gateways: [edge-gw]\n  http:\n"
        "    - route: [{destination: {host: b}}]\n      timeout: 1s\n"
    )
    g = _build(tmp_path, write, _svc("a") + _svc("b") + vs)
    edge = g.edge("shop/a", "shop/b")
    assert edge.timeout is None
    assert edge.virtual_service is None


def test_missing_workload_leaves_replicas_unknown(tmp_path: Path, write) -> None:
    only_service = (
        "apiVersion: v1\nkind: Service\nmetadata: {name: b, namespace: shop}\n"
        "spec:\n  selector: {app: nothing}\n"
    )
    g = _build(tmp_path, write, _svc("a") + only_service)
    b = g.node("shop/b")
    assert b.replicas is None and b.effective_min_replicas is None
    assert b.replicas_origin == Origin.UNKNOWN


def test_default_replicas_are_marked(tmp_path: Path, write) -> None:
    g = _build(tmp_path, write, _svc("a", replicas=None) + _svc("b"))
    a = g.node("shop/a")
    assert (a.replicas, a.replicas_origin) == (1, Origin.PLATFORM_DEFAULT)
