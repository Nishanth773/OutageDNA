"""Turn experiment results into findings with evidence level `measured`."""

import json
from pathlib import Path

from pydantic import ValidationError

from outagedna.ingest.errors import InputError
from outagedna.models.experiment import ExperimentResult
from outagedna.models.findings import (
    Confidence,
    Evidence,
    EvidenceLevel,
    Finding,
    Pattern,
    Severity,
)
from outagedna.rules.base import RuleConfig


def load_results(path: Path) -> ExperimentResult:
    try:
        return ExperimentResult.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        raise InputError(f"{path}: not a valid experiment result: {exc}") from exc


def _fmt(x: float) -> str:
    return f"{round(x, 2):g}"


def measured_finding(result: ExperimentResult, config: RuleConfig) -> Finding:
    per_request = result.measured_per_request
    baseline = result.simulated_baseline or 1.0
    multiplier = per_request / baseline
    if multiplier >= config.amplification_high:
        severity = Severity.HIGH
    elif multiplier >= config.amplification_medium:
        severity = Severity.MEDIUM
    else:
        severity = Severity.INFO
    statuses = ", ".join(f"{k}: {v}" for k, v in sorted(result.entry_statuses.items()))
    return Finding(
        rule_id="ODNA-EXP001",
        pattern=Pattern.RETRY_STORM,
        evidence_level=EvidenceLevel.MEASURED,
        severity=severity,
        base_severity=severity,
        confidence=Confidence.MEDIUM,
        title=(
            f"Measured in sandbox: {_fmt(per_request)} requests reached "
            f"{result.failed_service} per user request while it failed"
        ),
        affected_services=sorted({result.entrypoint, result.failed_service}),
        explanation=(
            f"In sandbox context {result.context}, namespace {result.namespace}, "
            f"{result.failed_service} was replaced by a server answering {result.fault_status}. "
            f"{result.requests_sent} requests sent to {result.entrypoint} produced "
            f"{result.target_requests_received} requests to {result.failed_service} "
            f"({_fmt(per_request)} per user request; healthy baseline in the model: "
            f"{_fmt(result.simulated_baseline)}). The simulation estimated "
            f"{_fmt(result.simulated_under_failure)}. A sandbox run shows what this "
            "configuration did there; production traffic, versions and settings can differ."
        ),
        evidence=[
            Evidence(fact=f"entrypoint responses: {statuses}"),
            Evidence(fact=f"run {result.started_at} to {result.finished_at}"),
            Evidence(fact=f"rolled back: {'yes' if result.rolled_back else 'NO'}"),
        ],
        metrics={
            "requests_sent": result.requests_sent,
            "target_requests_received": result.target_requests_received,
            "measured_per_request": per_request,
            "simulated_under_failure": result.simulated_under_failure,
            "simulated_baseline": result.simulated_baseline,
        },
    )
