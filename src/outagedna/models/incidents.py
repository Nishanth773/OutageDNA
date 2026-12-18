"""Public outage postmortems, summarised in our own words and linked to their source.

An incident reference on a finding means "a similar mechanism was described in this
postmortem". It never means the analysed system will fail the same way.
"""

import datetime
from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from outagedna.models.base import FrozenModel
from outagedna.models.findings import Pattern
from outagedna.models.incident_ref import IncidentRef


class SourceKind(StrEnum):
    POSTMORTEM = "postmortem"  # a write-up published by the affected organisation
    STATUS_REPORT = "status_report"  # an incident report on the organisation's status page


class IncidentSource(FrozenModel):
    url: str = Field(pattern=r"^https://\S+$")
    kind: SourceKind
    publisher: str


class Incident(FrozenModel):
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    title: str
    organization: str
    date: datetime.date  # first day of the incident, as the source states it
    source: IncidentSource
    patterns: list[Pattern] = Field(min_length=1)
    mechanism: str = Field(min_length=40)
    contributing_factors: list[str] = Field(default_factory=list)
    mitigations_reported: list[str] = Field(default_factory=list)
    outagedna_rules: list[str] = Field(default_factory=list)
    verified: bool = False
    verified_by: str | None = None
    verified_on: datetime.date | None = None

    @model_validator(mode="after")
    def _verified_needs_reviewer(self) -> Self:
        if self.verified and (not self.verified_by or self.verified_on is None):
            raise ValueError("a verified incident needs verified_by and verified_on")
        return self

    def ref(self) -> IncidentRef:
        return IncidentRef(
            id=self.id,
            title=self.title,
            organization=self.organization,
            date=self.date,
            url=self.source.url,
        )
