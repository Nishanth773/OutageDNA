from pathlib import Path

from tests.conftest import EXAMPLES

from outagedna.ingest.build import build_inventory
from outagedna.models.source import NoticeLevel


def _build(app: str):
    root = EXAMPLES / app
    return build_inventory(
        [root / "k8s", root / "istio"], root / "dependencies.yaml", base=EXAMPLES
    )


def test_shop_risky_inventory() -> None:
    inv = _build("shop-risky")
    assert inv.notices == []
    replicas = {w.name: w.replicas for w in inv.workloads}
    assert replicas == {"catalog": 2, "checkout": 3, "frontend": 2, "inventory": 1, "payment": 2}
    assert [a.min_replicas for a in inv.autoscalers] == [2]
    tries = {vs.hosts[0]: vs.http[0].retries.total_tries for vs in inv.virtual_services}
    assert tries == {"checkout": 4, "payment": 4, "api.cardprocessor.example": 3}
    timeouts = {vs.hosts[0]: vs.http[0].timeout for vs in inv.virtual_services}
    assert timeouts["checkout"] is None and timeouts["payment"] is None
    (dr,) = inv.destination_rules
    assert (dr.host, dr.has_outlier_detection, dr.max_retries) == ("payment", False, None)
    assert inv.workloads[0].source.file.startswith("shop-risky/k8s/")


def test_shop_hardened_inventory() -> None:
    inv = _build("shop-hardened")
    assert inv.notices == []
    assert all(w.replicas == 3 and w.has_spread for w in inv.workloads)
    assert len(inv.disruption_budgets) == 5
    assert all(vs.http[0].timeout is not None for vs in inv.virtual_services)
    assert all(dr.has_outlier_detection and dr.max_retries for dr in inv.destination_rules)


def test_cross_checks_and_skipped_kinds(tmp_path: Path, write) -> None:
    write(
        "deps.yaml",
        "apiVersion: outagedna.io/v1alpha1\nkind: ServiceDependencies\nmetadata: {name: t}\n"
        "spec:\n  defaultNamespace: shop\n  entrypoints: [web]\n  services:\n"
        "    - name: web\n      calls: [{target: api}]\n",
    )
    write(
        "m/all.yaml",
        "apiVersion: v1\nkind: Service\nmetadata: {name: web, namespace: shop}\n"
        "spec: {selector: {app: web}}\n---\n"
        "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: cfg}\n---\n"
        "apiVersion: networking.istio.io/v1\nkind: VirtualService\n"
        "metadata: {name: x, namespace: shop}\n"
        "spec:\n  hosts: ['*.example.com']\n  http: [{route: [{destination: {host: web}}]}]\n---\n"
        "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: bad}\nspec: {replicas: many}\n",
    )
    inv = build_inventory([tmp_path / "m"], tmp_path / "deps.yaml", base=tmp_path)
    codes = {(n.level, n.code) for n in inv.notices}
    assert (NoticeLevel.ERROR, "DEP-NO-SERVICE") in codes  # 'api' has no Service
    assert (NoticeLevel.WARNING, "DEP-NO-WORKLOAD") in codes  # 'web' selects nothing
    assert (NoticeLevel.INFO, "INGEST-SKIPPED") in codes  # ConfigMap
    assert (NoticeLevel.INFO, "ISTIO-UNKNOWN-HOST") in codes  # wildcard
    assert (NoticeLevel.WARNING, "INGEST-PARSE") in codes  # replicas: many
    parse = next(n for n in inv.notices if n.code == "INGEST-PARSE")
    assert parse.source is not None and parse.source.file == "m/all.yaml"
    assert inv.has_errors
