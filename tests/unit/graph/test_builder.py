from datetime import timedelta

import pytest
from tests.conftest import EXAMPLES

from outagedna.graph.builder import build_graph
from outagedna.ingest import istio_defaults
from outagedna.ingest.build import build_inventory
from outagedna.models.dependencies import Criticality
from outagedna.models.graph import NodeKind
from outagedna.models.inventory import Origin


def _graph(app: str):
    root = EXAMPLES / app
    inv = build_inventory([root / "k8s", root / "istio"], root / "dependencies.yaml", base=EXAMPLES)
    return build_graph(inv)


@pytest.fixture(scope="module")
def risky():
    return _graph("shop-risky")


@pytest.fixture(scope="module")
def hardened():
    return _graph("shop-hardened")


def test_nodes(risky) -> None:
    ids = [n.id for n in risky.nodes()]
    assert ids == [
        "ext/card-processor",
        "shop/catalog",
        "shop/checkout",
        "shop/frontend",
        "shop/inventory",
        "shop/payment",
    ]
    assert risky.entrypoints() == ["shop/frontend"]
    assert risky.node("ext/card-processor").kind == NodeKind.EXTERNAL
    assert risky.node("ext/card-processor").effective_min_replicas is None


def test_hpa_sets_effective_min_replicas(risky) -> None:
    frontend = risky.node("shop/frontend")
    assert (frontend.replicas, frontend.hpa_min_replicas, frontend.effective_min_replicas) == (
        2,
        2,
        2,
    )
    inventory = risky.node("shop/inventory")
    assert inventory.effective_min_replicas == 1
    assert inventory.has_pdb is False
    assert inventory.has_spread is False
    assert {s.file for s in inventory.sources} == {"shop-risky/k8s/inventory.yaml"}


@pytest.mark.parametrize(
    ("source", "target", "tries", "mesh_origin"),
    [
        ("shop/frontend", "shop/checkout", 4, Origin.EXPLICIT),
        ("shop/checkout", "shop/payment", 4, Origin.EXPLICIT),
        ("shop/payment", "ext/card-processor", 3, Origin.EXPLICIT),
        # No VirtualService for inventory: Istio mesh default (2 retries) x app retries (2).
        ("shop/checkout", "shop/inventory", 9, Origin.PLATFORM_DEFAULT),
        ("shop/catalog", "shop/inventory", 3, Origin.PLATFORM_DEFAULT),
        ("shop/frontend", "shop/catalog", 3, Origin.PLATFORM_DEFAULT),
    ],
)
def test_edge_tries(risky, source: str, target: str, tries: int, mesh_origin: Origin) -> None:
    edge = risky.edge(source, target)
    assert edge.tries == tries
    assert edge.mesh_retries.origin == mesh_origin


def test_risky_edge_policies(risky) -> None:
    pay = risky.edge("shop/checkout", "shop/payment")
    assert pay.timeout is None and pay.timeout_origin == Origin.PLATFORM_DEFAULT
    assert pay.mesh_retries.retry_on == "5xx"
    assert pay.has_outlier_detection is False
    assert pay.max_retries == istio_defaults.DEFAULT_MAX_RETRIES
    assert pay.max_retries_origin == Origin.PLATFORM_DEFAULT
    assert pay.destination_rule is not None
    assert pay.worst_case_latency is None
    checkout = risky.edge("shop/frontend", "shop/checkout")
    assert checkout.worst_case_latency == timedelta(seconds=8)  # 4 tries x 2s per try
    card = risky.edge("shop/payment", "ext/card-processor")
    assert card.timeout == timedelta(seconds=10)
    assert card.mesh_retries.retry_on == istio_defaults.VIRTUAL_SERVICE_DEFAULT_RETRY_ON
    assert risky.edge("shop/frontend", "shop/catalog").criticality == Criticality.SOFT


def test_hardened_policies_are_explicit(hardened) -> None:
    for edge in hardened.edges():
        assert edge.timeout is not None, edge
        assert edge.mesh_retries.origin == Origin.EXPLICIT
        assert edge.has_outlier_detection
        assert edge.max_retries_origin == Origin.EXPLICIT
        assert edge.policy_origin == Origin.EXPLICIT
    assert hardened.edge("shop/checkout", "shop/payment").tries == 1
    assert hardened.edge("shop/checkout", "shop/inventory").tries == 2
    assert all(n.has_pdb for n in hardened.nodes() if n.kind == NodeKind.INTERNAL)


def test_hard_reachability_skips_soft_edges(risky) -> None:
    reach = risky.reachable_from_entrypoints(hard_only=True)
    assert "shop/catalog" not in reach  # only reachable through a soft edge
    assert {"shop/frontend", "shop/checkout", "shop/inventory", "ext/card-processor"} <= reach
    assert "shop/catalog" in risky.reachable_from_entrypoints(hard_only=False)


def test_no_cycles_in_examples(risky, hardened) -> None:
    assert risky.cycles() == []
    assert hardened.cycles() == []
