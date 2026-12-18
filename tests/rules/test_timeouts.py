import pytest

from outagedna.models.findings import Confidence, Pattern, Severity
from outagedna.models.inventory import Origin
from outagedna.rules.base import RuleConfig, run_rules
from outagedna.rules.timeouts import (
    RULES,
    check_no_outlier_detection,
    check_no_route_timeout,
    check_not_analysed,
    check_retries_without_per_try_timeout,
    check_timeout_inversion,
)
from tests.rules.helpers import edge, graph, node

CFG = RuleConfig()


# ODNA-T001 -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("e", "expected"),
    [
        (edge("a", "b", timeout=2), None),
        (edge("a", "b", timeout=None), (Severity.MEDIUM, Confidence.HIGH)),
        (edge("a", "b", timeout=None, attempts=2), (Severity.HIGH, Confidence.HIGH)),
        (edge("a", "b", timeout=None, app=1), (Severity.HIGH, Confidence.HIGH)),
        # Mesh-default retries alone do not escalate.
        (
            edge("a", "b", timeout=None, attempts=2, retry_origin=Origin.PLATFORM_DEFAULT),
            (Severity.MEDIUM, Confidence.HIGH),
        ),
        (edge("a", "b", timeout=None, vs=False), (Severity.MEDIUM, Confidence.MEDIUM)),
        (edge("a", "b", timeout=None, hard=False), None),  # soft edge
        (edge("a", "b", timeout=None, policy=Origin.UNKNOWN), None),  # X001 instead
    ],
)
def test_t001(e, expected) -> None:
    found = check_no_route_timeout(graph([e]), CFG)
    if expected is None:
        assert found == []
    else:
        (f,) = found
        assert (f.severity, f.confidence) == expected
        assert f.rule_id == "ODNA-T001"
        assert f.pattern == Pattern.MISSING_TIMEOUT
        assert f.affected_services == ["a", "b"]


def test_t001_only_on_user_paths() -> None:
    # c is reachable from the entrypoint only through a soft edge.
    g = graph([edge("a", "c", hard=False), edge("c", "d", timeout=None)])
    assert check_no_route_timeout(g, CFG) == []


# ODNA-T002 -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("kwargs", "fires"),
    [
        ({"timeout": None, "attempts": 3}, True),
        ({"timeout": None, "attempts": 3, "per_try": 1.0}, False),
        ({"timeout": 5, "attempts": 3}, False),
        ({"timeout": None, "attempts": 0}, False),
        ({"timeout": None, "attempts": 2, "retry_origin": Origin.PLATFORM_DEFAULT}, False),
        ({"timeout": None, "attempts": 3, "hard": False}, True),  # any edge, not only user paths
    ],
)
def test_t002(kwargs, fires: bool) -> None:
    found = check_retries_without_per_try_timeout(graph([edge("a", "b", **kwargs)]), CFG)
    assert bool(found) is fires
    if fires:
        assert found[0].severity == Severity.HIGH


# ODNA-T003 -------------------------------------------------------------------
def test_t003_fires_without_outlier_detection() -> None:
    (f,) = check_no_outlier_detection(graph([edge("a", "b", outlier=False)]), CFG)
    assert (f.severity, f.pattern) == (Severity.MEDIUM, Pattern.MISSING_CIRCUIT_BREAKER)


def test_t003_lowered_for_single_replica_target() -> None:
    g = graph([edge("a", "b", outlier=False)], b=node("b", replicas=1))
    (f,) = check_no_outlier_detection(g, CFG)
    assert f.severity == Severity.LOW
    assert f.base_severity == Severity.MEDIUM


def test_t003_quiet_when_configured() -> None:
    assert check_no_outlier_detection(graph([edge("a", "b", outlier=True)]), CFG) == []


# ODNA-T004 -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("upstream", "downstream", "fires"),
    [
        (edge("a", "b", timeout=2), edge("b", "c", timeout=3), True),
        (edge("a", "b", timeout=2), edge("b", "c", timeout=2), False),  # equal is not inverted
        (edge("a", "b", timeout=2), edge("b", "c", timeout=1, app=2), True),  # 1s x 3 app tries
        (
            edge("a", "b", timeout=5),
            edge("b", "c", timeout=None, attempts=3, per_try=1.0),
            False,
        ),  # 4s
        (edge("a", "b", timeout=3), edge("b", "c", timeout=None, attempts=3, per_try=1.0), True),
        (edge("a", "b", timeout=2), edge("b", "c", timeout=None), False),  # unbounded: T001's job
        (edge("a", "b", timeout=None), edge("b", "c", timeout=9), False),
    ],
)
def test_t004(upstream, downstream, fires: bool) -> None:
    found = check_timeout_inversion(graph([upstream, downstream]), CFG)
    assert bool(found) is fires
    if fires:
        assert found[0].affected_services == ["a", "b", "c"]


# ODNA-X001 -------------------------------------------------------------------
def test_x001_reports_uncertain_policy() -> None:
    (f,) = check_not_analysed(graph([edge("a", "b", policy=Origin.UNKNOWN)]), CFG)
    assert (f.severity, f.pattern) == (Severity.INFO, Pattern.NOT_ANALYSED)


# Registry behaviour ----------------------------------------------------------------
def test_disabled_rules_are_skipped_and_results_sorted() -> None:
    g = graph([edge("a", "b", timeout=None, attempts=3, outlier=False)])
    all_ids = [f.rule_id for f in run_rules(g, RULES, CFG)]
    assert all_ids == ["ODNA-T001", "ODNA-T002", "ODNA-T003"]  # high, high, medium
    some = run_rules(g, RULES, RuleConfig(disabled_rules=frozenset({"ODNA-T002"})))
    assert "ODNA-T002" not in [f.rule_id for f in some]
