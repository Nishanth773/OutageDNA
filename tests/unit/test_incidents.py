import datetime
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from outagedna.incidents.library import (
    MAX_REFERENCES,
    LibraryError,
    load_library,
    similar_incidents,
    verified_incidents,
)
from outagedna.models.findings import Confidence, Finding, Pattern, Severity
from outagedna.models.incidents import Incident
from outagedna.report.findings import build_report
from outagedna.rules.base import RuleConfig
from outagedna.rules.registry import ALL_RULES

KNOWN_RULES = {r.rule_id for r in ALL_RULES}


def _incident(**over: object) -> Incident:
    data: dict[str, object] = {
        "id": "x-2020",
        "title": "t",
        "organization": "Org",
        "date": "2020-01-01",
        "source": {"url": "https://example.com/pm", "kind": "postmortem", "publisher": "Org"},
        "patterns": ["retry_storm"],
        "mechanism": "A long enough description of what happened in the incident.",
        "verified": True,
        "verified_by": "reviewer",
        "verified_on": "2026-01-01",
    }
    data.update(over)
    return Incident.model_validate(data)


def _finding(rule_id: str = "ODNA-R001", pattern: Pattern = Pattern.RETRY_STORM) -> Finding:
    return Finding(
        rule_id=rule_id,
        pattern=pattern,
        severity=Severity.HIGH,
        base_severity=Severity.HIGH,
        confidence=Confidence.HIGH,
        title="t",
        affected_services=["a"],
        explanation="e",
    )


# --- the packaged library -------------------------------------------------------------


def test_packaged_library_loads_and_has_entries() -> None:
    incidents = load_library()
    assert len(incidents) >= 6
    assert len({i.id for i in incidents}) == len(incidents)


def test_every_verified_entry_links_a_primary_source_and_reviewer() -> None:
    for i in verified_incidents():
        assert i.source.url.startswith("https://")
        assert i.verified_by and i.verified_on is not None


def test_entries_reference_only_existing_rules() -> None:
    for i in load_library():
        assert set(i.outagedna_rules) <= KNOWN_RULES, i.id


def test_entry_rules_fit_their_patterns() -> None:
    # A rule listed on an incident must belong to one of the incident's patterns.
    prefix = {"R": Pattern.RETRY_STORM, "S": Pattern.SPOF}
    for i in load_library():
        for rule in i.outagedna_rules:
            assert prefix[rule.split("-")[1][0]] in i.patterns, (i.id, rule)


# --- schema ---------------------------------------------------------------------------


def test_verified_needs_reviewer_and_date() -> None:
    with pytest.raises(ValidationError, match="verified_by"):
        _incident(verified_by=None)
    assert _incident(verified=False, verified_by=None, verified_on=None).verified is False


def test_source_must_be_https() -> None:
    with pytest.raises(ValidationError):
        _incident(source={"url": "http://example.com", "kind": "postmortem", "publisher": "O"})


def test_needs_at_least_one_pattern() -> None:
    with pytest.raises(ValidationError):
        _incident(patterns=[])


# --- loader ---------------------------------------------------------------------------

ENTRY = """\
id: {id}
title: t
organization: Org
date: 2020-01-01
source: {{url: "https://example.com", kind: postmortem, publisher: Org}}
patterns: [spof]
mechanism: A long enough description of what happened in the incident.
"""


def test_loader_requires_id_to_match_file_name(
    write: Callable[[str, str], Path], tmp_path: Path
) -> None:
    write("lib/a.yaml", ENTRY.format(id="b"))
    with pytest.raises(LibraryError, match="must match file name"):
        load_library(tmp_path / "lib")


def test_loader_reports_invalid_file(write: Callable[[str, str], Path], tmp_path: Path) -> None:
    write("lib/a.yaml", "id: a\n")
    with pytest.raises(LibraryError, match=r"a\.yaml"):
        load_library(tmp_path / "lib")


def test_loader_reads_directory(write: Callable[[str, str], Path], tmp_path: Path) -> None:
    write("lib/b.yaml", ENTRY.format(id="b"))
    write("lib/a.yaml", ENTRY.format(id="a"))
    assert [i.id for i in load_library(tmp_path / "lib")] == ["a", "b"]


# --- matching -------------------------------------------------------------------------


def test_matches_by_pattern_and_skips_unverified() -> None:
    lib = [
        _incident(id="spof-one", patterns=["spof"]),
        _incident(id="storm-unverified", verified=False, verified_by=None, verified_on=None),
        _incident(id="storm"),
    ]
    assert [r.id for r in similar_incidents(_finding(), lib)] == ["storm"]


def test_prefers_same_rule_then_newest_and_caps() -> None:
    lib = [
        _incident(id="old-same-rule", date="2010-01-01", outagedna_rules=["ODNA-R003"]),
        _incident(id="newest", date="2024-01-01"),
        _incident(id="middle", date="2020-01-01"),
    ]
    refs = similar_incidents(_finding("ODNA-R003"), lib)
    assert [r.id for r in refs] == ["old-same-rule", "newest"]
    assert len(refs) == MAX_REFERENCES
    assert refs[0].date == datetime.date(2010, 1, 1)
    assert refs[0].url == "https://example.com/pm"


def test_no_match_for_patterns_without_incidents() -> None:
    f = _finding("ODNA-T001", Pattern.MISSING_TIMEOUT)
    assert similar_incidents(f, verified_incidents()) == []


def test_report_attaches_incidents_without_changing_severity() -> None:
    f = _finding()
    report = build_report([f], RuleConfig(), incidents=[_incident()])
    out = report.findings[0]
    assert [r.id for r in out.similar_incidents] == ["x-2020"]
    assert out.model_copy(update={"similar_incidents": []}) == f
    assert build_report([f], RuleConfig(), incidents=[]).findings[0].similar_incidents == []


def test_docs_table_lists_every_entry() -> None:
    from tests.conftest import REPO_ROOT

    doc = (REPO_ROOT / "docs" / "incidents.md").read_text(encoding="utf-8")
    for i in load_library():
        assert f"`{i.id}`" in doc, i.id
