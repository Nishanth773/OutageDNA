import pytest

from outagedna.models.findings import Confidence, Pattern, Severity
from outagedna.models.graph import ServiceNode
from outagedna.models.inventory import Origin
from outagedna.rules.base import RuleConfig
from outagedna.rules.spof import (
    blast_radius,
    check_external_without_fallback,
    check_no_disruption_budget,
    check_no_spread,
    check_replicas_unknown,
    check_single_replica,
)
from tests.rules.helpers import edge, graph, node

CFG = RuleConfig()


def _n(name: str, **kw) -> ServiceNode:
    base = node(name, replicas=kw.pop("replicas", 3), entry=kw.pop("entry", False))
    return base.model_copy(update=kw)


# blast radius -----------------------------------------------------------------
def test_blast_radius_follows_hard_edges_only() -> None:
    g = graph([edge("a", "b"), edge("b", "d"), edge("a", "c", hard=False), edge("c", "d")])
    assert blast_radius(g, "d") == ["a", "b", "c"]  # c fails, but it does not take a down
    assert blast_radius(g, "c") == []
    assert blast_radius(g, "b") == ["a"]


# ODNA-S001 -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("edges", "overrides", "expected"),
    [
        # Shared by two callers on a user path: critical.
        (
            [edge("a", "b"), edge("a", "c"), edge("b", "d"), edge("c", "d")],
            {"d": 1},
            Severity.CRITICAL,
        ),
        # One caller, reaches the entrypoint: high.
        ([edge("a", "b")], {"b": 1}, Severity.HIGH),
        # Reached only through a soft edge: blast radius does not include the entrypoint.
        ([edge("a", "b", hard=False), edge("b", "c")], {"c": 1}, Severity.MEDIUM),
        # Only soft callers: nothing fails with it.
        ([edge("a", "b", hard=False)], {"b": 1}, None),
        # Two replicas: no finding.
        ([edge("a", "b")], {"b": 2}, None),
    ],
)
def test_s001_severity(edges, overrides, expected) -> None:
    nodes = {k: _n(k, replicas=v) for k, v in overrides.items()}
    found = check_single_replica(graph(edges, **nodes), CFG)
    if expected is None:
        assert found == []
    else:
        (f,) = found
        assert f.severity == expected
        assert f.pattern == Pattern.SPOF


def test_s001_single_replica_entrypoint() -> None:
    g = graph([edge("a", "b")], a=_n("a", replicas=1, entry=True))
    (f,) = check_single_replica(g, CFG)
    assert f.severity == Severity.HIGH
    assert f.affected_services == ["a"]


def test_s001_hpa_min_overrides_replicas() -> None:
    g = graph([edge("a", "b")], b=_n("b", replicas=1, hpa_min_replicas=3))
    assert check_single_replica(g, CFG) == []
    g = graph([edge("a", "b")], b=_n("b", replicas=4, hpa_min_replicas=1))
    assert len(check_single_replica(g, CFG)) == 1


def test_s001_default_replicas_lower_confidence() -> None:
    g = graph([edge("a", "b")], b=_n("b", replicas=1, replicas_origin=Origin.PLATFORM_DEFAULT))
    (f,) = check_single_replica(g, CFG)
    assert f.confidence == Confidence.MEDIUM


def test_s001_unknown_replicas_are_skipped() -> None:
    g = graph([edge("a", "b")], b=_n("b", replicas=None))
    assert check_single_replica(g, CFG) == []


# ODNA-S002 / S003 ------------------------------------------------------------
@pytest.mark.parametrize(
    ("check", "field"), [(check_no_disruption_budget, "has_pdb"), (check_no_spread, "has_spread")]
)
def test_s002_s003(check, field: str) -> None:
    missing = graph([edge("a", "b")], b=_n("b", **{field: False}))
    (f,) = check(missing, CFG)
    assert (f.severity, f.affected_services) == (Severity.LOW, ["b"])
    present = graph([edge("a", "b")], b=_n("b", **{field: True}))
    assert check(present, CFG) == []
    unknown = graph([edge("a", "b")], b=_n("b", **{field: None}))
    assert check(unknown, CFG) == []
    single = graph([edge("a", "b")], b=_n("b", replicas=1, **{field: False}))
    assert check(single, CFG) == []  # S001's job
    off_path = graph([edge("a", "b", hard=False)], b=_n("b", **{field: False}))
    assert check(off_path, CFG) == []


# ODNA-S004 -------------------------------------------------------------------
def _ext(name: str) -> ServiceNode:
    return node(name, external=True)


def test_s004_external_without_fallback() -> None:
    (f,) = check_external_without_fallback(graph([edge("a", "x")], x=_ext("x")), CFG)
    assert (f.severity, f.confidence) == (Severity.MEDIUM, Confidence.LOW)


def test_s004_raised_without_timeout() -> None:
    (f,) = check_external_without_fallback(graph([edge("a", "x", timeout=None)], x=_ext("x")), CFG)
    assert f.severity == Severity.HIGH


def test_s004_soft_call_with_fallback_is_fine() -> None:
    assert (
        check_external_without_fallback(graph([edge("a", "x", hard=False)], x=_ext("x")), CFG) == []
    )


# ODNA-X002 -------------------------------------------------------------------
def test_x002_reports_service_with_several_workloads() -> None:
    reviews = _n("b", replicas=None, workloads=["Deployment/b-v1", "Deployment/b-v2"])
    (f,) = check_replicas_unknown(graph([edge("a", "b")], b=reviews), CFG)
    assert (f.rule_id, f.severity, f.pattern) == ("ODNA-X002", Severity.INFO, Pattern.NOT_ANALYSED)
    assert f.affected_services == ["b"]
    assert "selects 2 workloads" in f.explanation
    assert [e.fact for e in f.evidence] == [
        "Service selects Deployment/b-v1",
        "Service selects Deployment/b-v2",
    ]


def test_x002_reports_service_without_workload() -> None:
    (f,) = check_replicas_unknown(graph([edge("a", "b")], b=_n("b", replicas=None)), CFG)
    assert "selects no Deployment or StatefulSet" in f.explanation


def test_x002_skips_known_replicas_and_externals() -> None:
    ext = node("x", external=True)  # externals never have replicas
    assert check_replicas_unknown(graph([edge("a", "b"), edge("b", "x")], x=ext), CFG) == []
