import pytest

from outagedna.models.findings import Confidence, Pattern, Severity
from outagedna.models.inventory import Origin
from outagedna.rules.base import RuleConfig
from outagedna.rules.retry_storm import (
    check_amplification,
    check_layered_retries,
    check_retries_in_cycle,
    check_retries_without_budget,
    worst_case_amplification,
)
from tests.rules.helpers import edge, graph, node

CFG = RuleConfig()


def _r(source: str, target: str, attempts: int, **kw):
    return edge(source, target, attempts=attempts, **kw)


# amplification pass ------------------------------------------------------------
def test_amplification_is_product_along_path() -> None:
    g = graph([_r("a", "b", 3), _r("b", "c", 3), _r("c", "d", 2)])
    amps = worst_case_amplification(g)
    assert {k: v.value for k, v in amps.items()} == {"a": 1, "b": 4, "c": 16, "d": 48}
    assert amps["d"].path == ("a", "b", "c", "d")


def test_amplification_takes_max_over_paths_and_records_it() -> None:
    g = graph([_r("a", "b", 1), _r("a", "c", 4), _r("b", "d", 1), _r("c", "d", 0)])
    d = worst_case_amplification(g)["d"]
    assert (d.value, d.path) == (5, ("a", "c", "d"))  # 5 x 1 beats 2 x 2


def test_amplification_counts_app_retries() -> None:
    g = graph([_r("a", "b", 2, app=2)])
    assert worst_case_amplification(g)["b"].value == 9


def test_amplification_ignores_soft_edges_and_cycles() -> None:
    g = graph([_r("a", "b", 5, hard=False), _r("a", "c", 1), _r("c", "d", 1), _r("d", "c", 1)])
    amps = worst_case_amplification(g)
    assert "b" not in amps
    assert "c" not in amps and "d" not in amps  # in a cycle: ODNA-R004


# ODNA-R001 -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("attempts", "expected"),
    [
        ((2, 1), None),  # 3 x 2 = 6
        ((2, 2), Severity.MEDIUM),  # 9: medium threshold is inclusive
        ((4, 4), Severity.MEDIUM),  # 25
        ((8, 2), Severity.HIGH),  # 27: high threshold is inclusive
    ],
)
def test_r001_thresholds(attempts, expected) -> None:
    g = graph([_r("a", "b", attempts[0]), _r("b", "c", attempts[1])])
    found = [f for f in check_amplification(g, CFG) if f.affected_services[-1] == "c"]
    if expected is None:
        assert found == []
    else:
        (f,) = found
        assert f.severity == expected
        assert f.pattern == Pattern.RETRY_STORM
        assert f.affected_services == ["a", "b", "c"]


def test_r001_escalates_for_single_replica_target() -> None:
    g = graph([_r("a", "b", 2), _r("b", "c", 2)], c=node("c", replicas=1))
    (f,) = check_amplification(g, CFG)
    assert (f.base_severity, f.severity) == (Severity.MEDIUM, Severity.HIGH)


def test_r001_default_retries_lower_confidence() -> None:
    g = graph([_r("a", "b", 2), _r("b", "c", 2, retry_origin=Origin.PLATFORM_DEFAULT)])
    (f,) = check_amplification(g, CFG)
    assert f.confidence == Confidence.MEDIUM


def test_r001_thresholds_are_configurable() -> None:
    g = graph([_r("a", "b", 1)])
    assert check_amplification(g, RuleConfig(amplification_medium=2))[0].severity == Severity.MEDIUM


# ODNA-R002 -------------------------------------------------------------------
def test_r002_layered_retries_below_threshold() -> None:
    (f,) = check_layered_retries(graph([_r("a", "b", 1), _r("b", "c", 1)]), CFG)  # 4x
    assert f.affected_services == ["a", "b", "c"]
    assert f.severity == Severity.MEDIUM


def test_r002_defers_to_r001_above_threshold() -> None:
    assert check_layered_retries(graph([_r("a", "b", 2), _r("b", "c", 2)]), CFG) == []


def test_r002_ignores_default_and_single_layer_retries() -> None:
    g = graph([_r("a", "b", 2, retry_origin=Origin.PLATFORM_DEFAULT), _r("b", "c", 1)])
    assert check_layered_retries(g, CFG) == []
    assert check_layered_retries(graph([_r("a", "b", 0), _r("b", "c", 3)]), CFG) == []


# ODNA-R003 -------------------------------------------------------------------
def _no_budget(source: str, target: str, attempts: int):
    e = _r(source, target, attempts, outlier=False)
    return e.model_copy(
        update={"max_retries_origin": Origin.PLATFORM_DEFAULT, "max_retries": 2**32 - 1}
    )


def test_r003_medium_off_storm_path_high_on_it() -> None:
    (f,) = check_retries_without_budget(graph([_no_budget("a", "b", 1)]), CFG)
    assert f.severity == Severity.MEDIUM
    g = graph([_no_budget("a", "b", 2), _r("b", "c", 2)])  # 9x to c
    (f,) = check_retries_without_budget(g, CFG)
    assert (f.severity, f.escalations) == (Severity.HIGH, ["on_amplification_path"])


def test_r003_quiet_with_budget_or_outlier_detection() -> None:
    assert check_retries_without_budget(graph([_r("a", "b", 3, outlier=False)]), CFG) == []
    with_outlier = _no_budget("a", "b", 3).model_copy(update={"has_outlier_detection": True})
    assert check_retries_without_budget(graph([with_outlier]), CFG) == []


# ODNA-R004 -------------------------------------------------------------------
def test_r004_cycle_with_retries() -> None:
    (f,) = check_retries_in_cycle(graph([_r("a", "b", 0), _r("b", "c", 1), _r("c", "b", 0)]), CFG)
    assert (f.severity, f.affected_services) == (Severity.HIGH, ["b", "c"])


def test_r004_cycle_without_retries_is_quiet() -> None:
    assert check_retries_in_cycle(graph([_r("a", "b", 0), _r("b", "a", 0)]), CFG) == []
