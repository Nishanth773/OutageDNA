"""Results of a sandbox experiment (evidence level: measured).

Written by `outagedna experiment run`, read by `outagedna analyze --experiment-results`.
Every number here was observed in a sandbox cluster or copied from the simulation for
comparison; nothing is estimated after the fact.
"""

from typing import Literal

from pydantic import Field

from outagedna.models.base import FrozenModel


class ExperimentResult(FrozenModel):
    api_version: Literal["outagedna.io/v1alpha1"] = "outagedna.io/v1alpha1"
    kind: Literal["ExperimentResult"] = "ExperimentResult"
    tool_version: str
    started_at: str  # UTC, ISO 8601
    finished_at: str
    context: str
    namespace: str
    failed_service: str
    mode: Literal["error"] = "error"
    fault_status: int
    entrypoint: str
    requests_sent: int = Field(ge=1)
    entry_statuses: dict[str, int]  # HTTP status (or "no_response") -> count
    target_requests_received: int = Field(ge=0)
    simulated_baseline: float  # requests to the failed service per user request, healthy
    simulated_under_failure: float  # same, with the service failing (model estimate)
    rolled_back: bool
    notes: list[str] = Field(default_factory=list)

    @property
    def measured_per_request(self) -> float:
        return self.target_requests_received / self.requests_sent
