from outagedna.models.findings import Severity


def test_severity_orders_by_rank_not_alphabet() -> None:
    assert Severity.HIGH > Severity.MEDIUM > Severity.LOW > Severity.INFO
    assert Severity.CRITICAL >= Severity.HIGH
    assert Severity.LOW <= Severity.LOW
    assert sorted([Severity.HIGH, Severity.INFO, Severity.CRITICAL]) == [
        Severity.INFO,
        Severity.HIGH,
        Severity.CRITICAL,
    ]


def test_severity_raise_and_lower_saturate() -> None:
    assert Severity.CRITICAL.raised() == Severity.CRITICAL
    assert Severity.INFO.lowered() == Severity.INFO
    assert Severity.MEDIUM.raised() == Severity.HIGH
