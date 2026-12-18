"""Failure-scenario model. Every expected number is derived by hand in the comments."""

import math

import pytest

from outagedna.models.inventory import Origin
from outagedna.rules.base import RuleConfig
from outagedna.simulation.findings import simulation_findings
from outagedna.simulation.model import (
    FailureMode,
    failing_call,
    scenarios,
    simulate,
)
from tests.rules.helpers import edge, graph

ERROR, HANG = FailureMode.ERROR, FailureMode.HANG


# --- one call --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "callee_seconds", "attempts", "seconds"),
    [
        # Fast failure: every try is made; 3 mesh x 2 app = 6, no time spent.
        ({"attempts": 2, "app": 1, "timeout": None}, 0.0, 6, 0.0),
        # Hang, perTryTimeout 1s, no route timeout: 3 tries x 1s.
        ({"attempts": 2, "per_try": 1.0, "timeout": None}, math.inf, 3, 3.0),
        # Hang, perTryTimeout 1s, route 2.5s: ceil(2.5/1) = 3 tries fit, capped at 2.5s.
        ({"attempts": 4, "per_try": 1.0, "timeout": 2.5}, math.inf, 3, 2.5),
        # Hang, route timeout only: perTryTimeout defaults to it, so 1 try of 2s.
        ({"attempts": 2, "timeout": 2.0}, math.inf, 1, 2.0),
        # Hang, no timeouts: 3 tries that never end.
        ({"attempts": 2, "timeout": None}, math.inf, 3, math.inf),
        # Callee fails after 0.5s, perTry 1s: 3 tries x 0.5s, then app retry doubles it.
        ({"attempts": 2, "per_try": 1.0, "timeout": None, "app": 1}, 0.5, 6, 3.0),
    ],
)
def test_failing_call(
    kwargs: dict[str, object], callee_seconds: float, attempts: int, seconds: float
) -> None:
    out = failing_call(edge("a", "b", **kwargs), callee_seconds)  # type: ignore[arg-type]
    assert out.attempts == attempts
    assert out.seconds == seconds


# --- whole graph -----------------------------------------------------------------------


def _chain() -> list:
    # a -> b (3 tries) -> c (3 tries x 2 app = 6), and a -> d -> c (soft, 1 try each)
    return [
        edge("a", "b", attempts=2, timeout=None),
        edge("b", "c", attempts=2, app=1, timeout=None),
        edge("a", "d", hard=False, timeout=None),
        edge("d", "c", timeout=None),
    ]


def test_load_multiplies_along_failing_hard_calls_and_sums_fan_in() -> None:
    s = simulate(graph(_chain()), "c", ERROR)
    # b fails (hard c), so a retries b 3x; b sends 6 per request: c gets 18 via b.
    # d fails too (hard c); a -> d has 1 try; d -> c 1 try: c gets 1 via d. Total 19.
    # Healthy: c gets 1 via b + 1 via d = 2.
    c = s.load("c")
    assert c is not None and (c.baseline, c.under_failure) == (2, 19)
    b = s.load("b")
    assert b is not None and b.under_failure == 3
    assert s.failing == {"a", "b", "c", "d"}
    assert s.peak() == c


def test_soft_call_does_not_fail_the_caller() -> None:
    s = simulate(graph(_chain()), "d", ERROR)
    assert s.failing == {"d"}
    assert not s.entrypoints["a"].fails


def test_hang_without_timeouts_is_unbounded_even_on_a_soft_call() -> None:
    s = simulate(graph(_chain()), "d", HANG)
    assert math.isinf(s.entrypoints["a"].seconds)
    assert not s.entrypoints["a"].fails


def test_slow_answer_within_timeout_is_not_a_failure() -> None:
    # c hangs; b -> c bounded at 1s; a -> b has a 5s route timeout, so b's 1s error
    # reaches a as a failure after 1s (b fails, hard).
    g = graph([edge("a", "b", timeout=5.0), edge("b", "c", timeout=1.0)])
    s = simulate(g, "c", HANG)
    assert s.entrypoints["a"].fails and s.entrypoints["a"].seconds == 1.0
    # Soft version: b answers late (fallback after 1s) and a's 5s timeout is not hit.
    g = graph([edge("a", "b", timeout=5.0), edge("b", "c", timeout=1.0, hard=False)])
    s = simulate(g, "c", HANG)
    assert s.failing == {"c"}
    assert s.entrypoints["a"].seconds == 1.0


def test_slow_answer_beyond_callers_timeout_counts_as_failure() -> None:
    # b answers after 3s via soft fallback, but a waits only 2s per try: a's call fails.
    g = graph([edge("a", "b", timeout=2.0), edge("b", "c", timeout=3.0, hard=False)])
    s = simulate(g, "c", HANG)
    assert s.entrypoints["a"].fails and s.entrypoints["a"].seconds == 2.0


def test_cycles_are_left_out() -> None:
    g = graph([edge("a", "b"), edge("b", "c"), edge("c", "b")])
    assert scenarios(g) == []
    s = simulate(g, "b", ERROR)
    assert s.excluded == ("b", "c")
    assert s.loads[0].service == "a"


def test_scenarios_cover_every_non_entry_service_in_both_modes() -> None:
    got = [(s.failed_service, s.mode) for s in scenarios(graph(_chain()))]
    assert got == [(n, m) for n in ["b", "c", "d"] for m in (ERROR, HANG)]


def test_defaults_and_uncertain_policy_are_flagged() -> None:
    g = graph([edge("a", "b", retry_origin=Origin.PLATFORM_DEFAULT, policy=Origin.UNKNOWN)])
    s = simulate(g, "b", ERROR)
    assert s.uses_defaults and s.uncertain_policy


# --- findings --------------------------------------------------------------------------


def test_findings_are_simulated_and_thresholded() -> None:
    found = simulation_findings(graph(_chain()), RuleConfig())
    ids = sorted((f.rule_id, f.metrics.get("failed_service")) for f in found)
    # c error: 19/2 = 9.5x >= 9 -> SIM001. Hangs with no timeouts anywhere -> SIM002 for
    # b, c, d (a waits forever in each).
    assert ids == [
        ("ODNA-SIM001", "c"),
        ("ODNA-SIM002", "b"),
        ("ODNA-SIM002", "c"),
        ("ODNA-SIM002", "d"),
    ]
    assert all(f.evidence_level == "simulated" for f in found)
    assert all(f.confidence != "high" for f in found)
    higher = simulation_findings(graph(_chain()), RuleConfig(amplification_medium=10))
    assert "ODNA-SIM001" not in {f.rule_id for f in higher}


def test_disabled_simulation_rule_is_skipped() -> None:
    cfg = RuleConfig(disabled_rules=frozenset({"ODNA-SIM002"}))
    assert {f.rule_id for f in simulation_findings(graph(_chain()), cfg)} == {"ODNA-SIM001"}
