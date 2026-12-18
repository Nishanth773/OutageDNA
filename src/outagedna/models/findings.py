"""Findings produced by rules, simulation and experiments.

Each evidence level has its own meaning and its own report section. Rules only ever
produce EvidenceLevel.STATIC findings.
"""

from enum import StrEnum
from typing import Any

from pydantic import Field

from outagedna.models.base import FrozenModel
from outagedna.models.incident_ref import IncidentRef
from outagedna.models.source import SourceRef


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return _SEVERITY_ORDER.index(self)

    # Order by rank, not alphabetically as str would.
    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Severity):
            return NotImplemented
        return self.rank < other.rank

    def __le__(self, other: object) -> bool:
        if not isinstance(other, Severity):
            return NotImplemented
        return self.rank <= other.rank

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, Severity):
            return NotImplemented
        return self.rank > other.rank

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, Severity):
            return NotImplemented
        return self.rank >= other.rank

    __hash__ = str.__hash__

    def raised(self, steps: int = 1) -> "Severity":
        return _SEVERITY_ORDER[min(self.rank + steps, len(_SEVERITY_ORDER) - 1)]

    def lowered(self, steps: int = 1) -> "Severity":
        return _SEVERITY_ORDER[max(self.rank - steps, 0)]


_SEVERITY_ORDER = [Severity.INFO, Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL]


class Confidence(StrEnum):
    HIGH = "high"  # every input was explicit in YAML
    MEDIUM = "medium"  # relies on a documented Istio or Kubernetes default
    LOW = "low"  # relies on the dependency file alone, or on uncertain policy


class EvidenceLevel(StrEnum):
    STATIC = "static"  # configuration matches a risk rule; not proof of failure
    SIMULATED = "simulated"  # a model predicts an effect under stated assumptions
    MEASURED = "measured"  # an experiment in a sandbox observed an effect


class Pattern(StrEnum):
    RETRY_STORM = "retry_storm"
    SPOF = "spof"
    MISSING_TIMEOUT = "missing_timeout"
    MISSING_CIRCUIT_BREAKER = "missing_circuit_breaker"
    NOT_ANALYSED = "not_analysed"


class Evidence(FrozenModel):
    """One fact that triggered the finding, with where it came from."""

    fact: str
    source: SourceRef | None = None


class Finding(FrozenModel):
    rule_id: str
    pattern: Pattern
    evidence_level: EvidenceLevel = EvidenceLevel.STATIC
    severity: Severity
    base_severity: Severity
    escalations: list[str] = Field(default_factory=list)
    confidence: Confidence
    title: str
    affected_services: list[str]
    explanation: str
    evidence: list[Evidence] = Field(default_factory=list)
    suggested_fixes: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    # Public postmortems that describe a similar mechanism. Added by the report builder,
    # never by rules, and never used to decide severity.
    similar_incidents: list[IncidentRef] = Field(default_factory=list)

    def sort_key(self) -> tuple[int, str, tuple[str, ...]]:
        return (-self.severity.rank, self.rule_id, tuple(self.affected_services))
