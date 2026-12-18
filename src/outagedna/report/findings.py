"""Build and render analysis reports.

Static, simulated and measured results always stay in separate sections.
"""

from outagedna import __version__
from outagedna.config import Suppression
from outagedna.incidents.library import attach_incidents, verified_incidents
from outagedna.ingest import istio_defaults
from outagedna.models.findings import EvidenceLevel, Finding
from outagedna.models.incidents import Incident
from outagedna.models.report import (
    Assumptions,
    Report,
    Summary,
    SuppressedFinding,
    ToolInfo,
    UnusedSuppression,
)
from outagedna.rules.base import RuleConfig

DISCLAIMER = (
    "These findings are configuration risk indicators derived from deterministic rules. "
    "They do not prove that a failure will occur."
)
INCIDENT_NOTE = (
    "Similar incidents are public postmortems describing a comparable mechanism. "
    "They do not mean this system will fail the same way."
)


def build_report(
    findings: list[Finding],
    config: RuleConfig,
    suppressions: list[Suppression] | None = None,
    incidents: tuple[Incident, ...] | list[Incident] | None = None,
    simulation_assumptions: tuple[str, ...] = (),
) -> Report:
    """Assemble the report.

    `incidents` defaults to the packaged verified library; pass an empty list to attach none.
    """
    suppressions = suppressions or []
    library = verified_incidents() if incidents is None else incidents
    static = [f for f in findings if f.evidence_level == EvidenceLevel.STATIC]
    static = attach_incidents(static, library)
    active: list[Finding] = []
    suppressed: list[SuppressedFinding] = []
    used: set[int] = set()
    for f in static:
        match = next((i for i, s in enumerate(suppressions) if s.matches(f)), None)
        if match is None:
            active.append(f)
        else:
            used.add(match)
            suppressed.append(SuppressedFinding(finding=f, reason=suppressions[match].reason))
    counts = {s: sum(1 for f in active if f.severity.value == s) for s in Summary.model_fields}
    return Report(
        tool=ToolInfo(version=__version__),
        assumptions=Assumptions(
            istio_defaults_version=istio_defaults.ISTIO_VERSION,
            amplification_medium=config.amplification_medium,
            amplification_high=config.amplification_high,
            disabled_rules=sorted(config.disabled_rules),
            simulation_assumptions=list(simulation_assumptions),
        ),
        disclaimer=DISCLAIMER,
        summary=Summary(**counts),
        findings=active,
        suppressed=suppressed,
        unused_suppressions=[
            UnusedSuppression(rule=s.rule, services=s.services)
            for i, s in enumerate(suppressions)
            if i not in used
        ],
        simulation_results=[f for f in findings if f.evidence_level == EvidenceLevel.SIMULATED],
        experiment_results=[f for f in findings if f.evidence_level == EvidenceLevel.MEASURED],
    )


def _finding_lines(f: Finding) -> list[str]:
    lines = [f"[{f.severity.value.upper()}] {f.rule_id}  {f.title}"]
    conf = f"  Confidence: {f.confidence.value}"
    if f.escalations:
        conf += f"  (base {f.base_severity.value}; {', '.join(f.escalations)})"
    lines.append(conf)
    lines.append(f"  Why:  {f.explanation}")
    if f.evidence:
        lines.append("  Evidence:")
        for ev in f.evidence:
            if ev.source:
                where = ev.source.short()
            elif f.evidence_level == EvidenceLevel.STATIC:
                where = "(dependency file or default)"
            elif f.evidence_level == EvidenceLevel.SIMULATED:
                where = "(model)"
            else:
                where = "(sandbox run)"
            lines.append(f"        {where:<44} {ev.fact}")
    if f.suggested_fixes:
        lines.append("  Suggested fix:")
        lines += [f"        - {fix}" for fix in f.suggested_fixes]
    if f.similar_incidents:
        lines.append("  Similar mechanism described in:")
        for ref in f.similar_incidents:
            lines.append(f"        - {ref.organization}, {ref.date.isoformat()}: {ref.title}")
            lines.append(f"          {ref.url}")
    return lines


def _simulation_lines(report: Report) -> list[str]:
    assumptions = report.assumptions.simulation_assumptions
    if not assumptions:
        return ["SIMULATION RESULTS   not run (add --simulate)"]
    lines = [
        "SIMULATION RESULTS  (model estimates, not measurements; not counted in the summary "
        "or exit code)",
        "  Assumptions:",
        *(f"    - {a}" for a in assumptions),
    ]
    if not report.simulation_results:
        lines += ["", "  none"]
    for f in report.simulation_results:
        lines += ["", *_finding_lines(f)]
    return [*lines, ""]


def _experiment_lines(report: Report) -> list[str]:
    if not report.experiment_results:
        return ["EXPERIMENT RESULTS   none (experiments run only in a sandbox cluster)"]
    lines = [
        "EXPERIMENT RESULTS  (measured in a sandbox cluster; not counted in the summary or "
        "exit code)"
    ]
    for f in report.experiment_results:
        lines += ["", *_finding_lines(f)]
    return lines


def render_text(report: Report, inputs_label: str) -> str:
    a = report.assumptions
    lines = [
        f"OutageDNA {report.tool.version}  static analysis of {inputs_label}",
        f"Istio defaults: {a.istio_defaults_version} (assumed; MeshConfig not supplied)  |  "
        f"amplification thresholds: {a.amplification_medium}x medium, "
        f"{a.amplification_high}x high",
    ]
    if a.disabled_rules:
        lines.append(f"Disabled rules: {', '.join(a.disabled_rules)}")
    lines += ["", "STATIC FINDINGS  (configuration risk indicators, not proof of failure)"]
    if not report.findings:
        lines += ["", "  none"]
    for f in report.findings:
        lines += ["", *_finding_lines(f)]
    if report.suppressed:
        lines += ["", "SUPPRESSED  (excluded from the summary and exit code)"]
        for s in report.suppressed:
            f = s.finding
            lines.append(f"  [{f.severity.value.upper()}] {f.rule_id}  {f.title}")
            lines.append(f"      reason: {s.reason}")
    for u in report.unused_suppressions:
        lines.append(
            f"WARNING: suppression for {u.rule} on {', '.join(u.services)} matched nothing; "
            "remove it if the risk is fixed"
        )
    counts = report.summary.model_dump()
    lines += [
        "",
        "Summary: " + ", ".join(f"{n} {sev}" for sev, n in counts.items()),
        "",
        *_simulation_lines(report),
        *_experiment_lines(report),
        "",
        report.disclaimer,
    ]
    if any(f.similar_incidents for f in report.findings):
        lines.append(INCIDENT_NOTE)
    return "\n".join(lines)


def render_json(report: Report) -> str:
    return report.model_dump_json(indent=2)
