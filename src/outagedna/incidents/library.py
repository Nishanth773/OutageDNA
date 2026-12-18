"""Load the incident library and match incidents to findings.

Matching is by pattern tag only. It adds context to a finding; it never changes whether a
finding exists or how severe it is.
"""

from functools import cache
from importlib import resources
from pathlib import Path

import yaml
from pydantic import ValidationError

from outagedna.models.findings import Finding
from outagedna.models.incident_ref import IncidentRef
from outagedna.models.incidents import Incident

MAX_REFERENCES = 2


class LibraryError(Exception):
    """The incident library is malformed. This is a packaging bug, not a user input error."""


def _files(directory: Path | None) -> list[tuple[str, str]]:
    if directory is not None:
        return [(p.name, p.read_text(encoding="utf-8")) for p in sorted(directory.glob("*.yaml"))]
    data = resources.files("outagedna.incidents") / "data"
    entries = [e for e in data.iterdir() if e.name.endswith(".yaml")]
    return [(e.name, e.read_text(encoding="utf-8")) for e in sorted(entries, key=lambda e: e.name)]


def load_library(directory: Path | None = None) -> list[Incident]:
    """Every incident in the library, verified or not, sorted by id."""
    incidents: list[Incident] = []
    for name, text in _files(directory):
        try:
            incident = Incident.model_validate(yaml.safe_load(text))
        except (yaml.YAMLError, ValidationError) as exc:
            raise LibraryError(f"incident file {name}: {exc}") from exc
        if f"{incident.id}.yaml" != name:
            raise LibraryError(f"incident file {name}: id {incident.id!r} must match file name")
        incidents.append(incident)
    return sorted(incidents, key=lambda i: i.id)


@cache
def verified_incidents() -> tuple[Incident, ...]:
    """The packaged incidents that may be shown in reports."""
    return tuple(i for i in load_library() if i.verified)


def similar_incidents(
    finding: Finding, incidents: tuple[Incident, ...] | list[Incident]
) -> list[IncidentRef]:
    """Up to MAX_REFERENCES verified incidents sharing the finding's pattern.

    Incidents that list the finding's rule id come first, then the most recent.
    """
    candidates = [i for i in incidents if i.verified and finding.pattern in i.patterns]
    candidates.sort(key=lambda i: i.id)
    candidates.sort(key=lambda i: i.date, reverse=True)
    candidates.sort(key=lambda i: finding.rule_id not in i.outagedna_rules)
    return [i.ref() for i in candidates[:MAX_REFERENCES]]


def attach_incidents(
    findings: list[Finding], incidents: tuple[Incident, ...] | list[Incident]
) -> list[Finding]:
    return [
        f.model_copy(update={"similar_incidents": similar_incidents(f, incidents)})
        for f in findings
    ]
