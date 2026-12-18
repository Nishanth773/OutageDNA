"""Turn failure scenarios into findings with evidence level `simulated`.

These are model estimates under ASSUMPTIONS. They are reported in their own section and
never change the static findings, the summary or the exit code.
"""

import math

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.findings import (
    Confidence,
    Evidence,
    EvidenceLevel,
    Finding,
    Pattern,
    Severity,
)
from outagedna.rules.base import RuleConfig
from outagedna.simulation.model import FailureMode, ScenarioResult, scenarios

CAVEAT = (
    "This is a model estimate under the simulation assumptions listed in the report, "
    "not a measurement."
)


def _confidence(s: ScenarioResult) -> Confidence:
    return Confidence.LOW if s.uncertain_policy else Confidence.MEDIUM


def _fmt(x: float) -> str:
    return f"{x:g}"


def _load_finding(s: ScenarioResult, config: RuleConfig) -> Finding | None:
    peak = s.peak()
    if s.mode != FailureMode.ERROR or peak is None:
        return None
    mult = peak.multiplier
    if mult < config.amplification_medium:
        return None
    severity = Severity.HIGH if mult >= config.amplification_high else Severity.MEDIUM
    grown = [x for x in s.loads if x.multiplier > 1]
    return Finding(
        rule_id="ODNA-SIM001",
        pattern=Pattern.RETRY_STORM,
        evidence_level=EvidenceLevel.SIMULATED,
        severity=severity,
        base_severity=severity,
        confidence=_confidence(s),
        title=f"If {s.failed_service} fails, load on {peak.service} grows {_fmt(mult)}x",
        affected_services=sorted({s.failed_service, peak.service}),
        explanation=(
            f"With {s.failed_service} failing fast, retries at every layer raise requests "
            f"to {peak.service} from {_fmt(peak.baseline)} to {_fmt(peak.under_failure)} per "
            f"user request ({_fmt(mult)}x). A failing service that keeps receiving this many "
            f"retries recovers more slowly. {CAVEAT}"
        ),
        evidence=[
            Evidence(
                fact=(
                    f"{x.service}: {_fmt(x.baseline)} -> {_fmt(x.under_failure)} requests "
                    f"per user request ({_fmt(x.multiplier)}x)"
                )
            )
            for x in grown
        ],
        suggested_fixes=[
            "Retry at one layer only and set `connectionPool.http.maxRetries` as a budget.",
            "Add outlier detection so failing endpoints are ejected instead of retried.",
        ],
        metrics={
            "failed_service": s.failed_service,
            "mode": s.mode.value,
            "multiplier": mult,
            "baseline": peak.baseline,
            "under_failure": peak.under_failure,
        },
    )


def _wait_findings(s: ScenarioResult) -> list[Finding]:
    if s.mode != FailureMode.HANG:
        return []
    findings = []
    for entry, outcome in sorted(s.entrypoints.items()):
        if not math.isinf(outcome.seconds):
            continue
        result = "and then fail" if outcome.fails else "even though the call has a fallback"
        findings.append(
            Finding(
                rule_id="ODNA-SIM002",
                pattern=Pattern.MISSING_TIMEOUT,
                evidence_level=EvidenceLevel.SIMULATED,
                severity=Severity.HIGH,
                base_severity=Severity.HIGH,
                confidence=_confidence(s),
                title=f"If {s.failed_service} hangs, requests to {entry} never complete",
                affected_services=sorted({entry, s.failed_service}),
                explanation=(
                    f"With {s.failed_service} accepting requests but never answering, no "
                    f"timeout on the calls between {entry} and {s.failed_service} ends the "
                    f"wait, so user requests at {entry} wait without limit {result}. "
                    f"Waiting requests hold connections and threads. {CAVEAT}"
                ),
                suggested_fixes=[
                    "Set a route `timeout` (and `perTryTimeout` with retries) on every call "
                    f"on the paths from {entry} to {s.failed_service}, soft calls included.",
                ],
                metrics={"failed_service": s.failed_service, "mode": s.mode.value},
            )
        )
    return findings


def simulation_findings(graph: ServiceGraph, config: RuleConfig) -> list[Finding]:
    findings: list[Finding] = []
    for s in scenarios(graph):
        load = _load_finding(s, config)
        if load is not None:
            findings.append(load)
        findings.extend(_wait_findings(s))
    findings = [f for f in findings if f.rule_id not in config.disabled_rules]
    return sorted(findings, key=lambda f: f.sort_key())
