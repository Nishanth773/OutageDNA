"""The analysis report. Its JSON schema is published in docs/report-schema.json."""

from typing import Literal

from pydantic import Field

from outagedna.models.base import FrozenModel
from outagedna.models.findings import Finding

REPORT_SCHEMA_VERSION: Literal["1"] = "1"


class ToolInfo(FrozenModel):
    name: Literal["outagedna"] = "outagedna"
    version: str


class Assumptions(FrozenModel):
    istio_defaults_version: str
    mesh_config_supplied: bool = False
    amplification_medium: int
    amplification_high: int
    disabled_rules: list[str] = Field(default_factory=list)
    # Empty unless simulation ran; then the model's stated assumptions.
    simulation_assumptions: list[str] = Field(default_factory=list)


class SuppressedFinding(FrozenModel):
    finding: Finding
    reason: str


class UnusedSuppression(FrozenModel):
    rule: str
    services: list[str]


class Summary(FrozenModel):
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    info: int = 0


class Report(FrozenModel):
    schema_version: Literal["1"] = REPORT_SCHEMA_VERSION
    tool: ToolInfo
    assumptions: Assumptions
    disclaimer: str
    summary: Summary  # counts active static findings only
    findings: list[Finding]  # static findings, not suppressed
    suppressed: list[SuppressedFinding] = Field(default_factory=list)
    unused_suppressions: list[UnusedSuppression] = Field(default_factory=list)
    simulation_results: list[Finding] = Field(default_factory=list)
    experiment_results: list[Finding] = Field(default_factory=list)
