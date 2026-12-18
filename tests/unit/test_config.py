from pathlib import Path

import pytest

from outagedna.config import Suppression, load_config
from outagedna.ingest.errors import InputError
from outagedna.models.findings import Confidence, Finding, Pattern, Severity
from outagedna.report.findings import build_report
from outagedna.rules.base import RuleConfig


def _finding(rule: str, services: list[str], severity: Severity = Severity.HIGH) -> Finding:
    return Finding(
        rule_id=rule,
        pattern=Pattern.SPOF,
        severity=severity,
        base_severity=severity,
        confidence=Confidence.HIGH,
        title="t",
        affected_services=services,
        explanation="e",
    )


def test_defaults_without_file() -> None:
    cfg = load_config(None)
    assert cfg.rule_config() == RuleConfig()


def test_full_file(write) -> None:
    path = write(
        "outagedna.toml",
        '[rules]\ndisabled = ["ODNA-S003"]\namplification_medium = 4\namplification_high = 8\n'
        '[[suppressions]]\nrule = "ODNA-S004"\nservices = ["ext/x"]\n'
        'reason = "accepted risk, see ADR 7"\n',
    )
    cfg = load_config(path)
    rc = cfg.rule_config(["ODNA-T003"])
    assert rc.disabled_rules == {"ODNA-S003", "ODNA-T003"}
    assert (rc.amplification_medium, rc.amplification_high) == (4, 8)
    assert cfg.suppressions[0].rule == "ODNA-S004"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[rules]\nunknown = 1\n", "unknown"),
        ("[rules]\namplification_medium = 30\namplification_high = 10\n", "amplification_high"),
        ('[[suppressions]]\nrule = "ODNA-S004"\nservices = ["a"]\nreason = "short"\n', "reason"),
        (
            '[[suppressions]]\nrule = "S004"\nservices = ["a"]\nreason = "long enough reason"\n',
            "rule",
        ),
        (
            '[[suppressions]]\nrule = "ODNA-S004"\nservices = []\nreason = "long enough reason"\n',
            "services",
        ),
        ("[rules\n", "invalid TOML"),
    ],
)
def test_invalid_config(write, text: str, message: str) -> None:
    with pytest.raises(InputError, match=message):
        load_config(write("outagedna.toml", text))


def test_missing_config_file(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="cannot read"):
        load_config(tmp_path / "nope.toml")


def test_suppression_matching_and_report() -> None:
    s = Suppression(rule="ODNA-S001", services=["inv"], reason="accepted for the demo")
    unused = Suppression(rule="ODNA-R001", services=["gone"], reason="no longer relevant")
    a = _finding("ODNA-S001", ["inv", "checkout"])
    b = _finding("ODNA-S001", ["payment"])
    c = _finding("ODNA-T001", ["inv"], Severity.LOW)
    report = build_report([a, b, c], RuleConfig(), [s, unused], incidents=[])
    assert [f.affected_services for f in report.findings] == [["payment"], ["inv"]]
    assert [x.finding for x in report.suppressed] == [a]
    assert report.suppressed[0].reason == "accepted for the demo"
    assert [u.rule for u in report.unused_suppressions] == ["ODNA-R001"]
    assert report.summary.high == 1 and report.summary.low == 1
