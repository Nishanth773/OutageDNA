"""Render analysis results. Static, simulated and measured results stay in separate sections."""

import json
from typing import Any

from outagedna import __version__
from outagedna.ingest import istio_defaults
from outagedna.models.findings import EvidenceLevel, Finding, Severity

REPORT_SCHEMA_VERSION = "1"
DISCLAIMER = (
    "These findings are configuration risk indicators derived from deterministic rules. "
    "They do not prove that a failure will occur."
)


def summary_counts(findings: list[Finding]) -> dict[str, int]:
    order = [Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM, Severity.LOW, Severity.INFO]
    return {s.value: sum(1 for f in findings if f.severity == s) for s in order}


def render_text(findings: list[Finding], inputs_label: str) -> str:
    static = [f for f in findings if f.evidence_level == EvidenceLevel.STATIC]
    lines = [
        f"OutageDNA {__version__}  static analysis of {inputs_label}",
        f"Istio defaults: {istio_defaults.ISTIO_VERSION} (assumed; MeshConfig not supplied)",
        "",
        "STATIC FINDINGS  (configuration risk indicators, not proof of failure)",
    ]
    if not static:
        lines += ["", "  none"]
    for f in static:
        lines.append("")
        lines.append(f"[{f.severity.value.upper()}] {f.rule_id}  {f.title}")
        conf = f"  Confidence: {f.confidence.value}"
        if f.escalations:
            conf += f"  (base {f.base_severity.value}; {', '.join(f.escalations)})"
        lines.append(conf)
        lines.append(f"  Why:  {f.explanation}")
        if f.evidence:
            lines.append("  Evidence:")
            for ev in f.evidence:
                where = f"{ev.source.short():<40} " if ev.source else f"{'(no file)':<40} "
                lines.append(f"        {where}{ev.fact}")
        if f.suggested_fixes:
            lines.append("  Suggested fix:")
            lines += [f"        - {fix}" for fix in f.suggested_fixes]
    counts = summary_counts(static)
    lines += [
        "",
        "Summary: " + ", ".join(f"{n} {sev}" for sev, n in counts.items()),
        "",
        "SIMULATION RESULTS   none (simulation is not implemented yet)",
        "EXPERIMENT RESULTS   none (experiments run only in a sandbox cluster)",
        "",
        DISCLAIMER,
    ]
    return "\n".join(lines)


def to_dict(findings: list[Finding]) -> dict[str, Any]:
    def by(level: EvidenceLevel) -> list[dict[str, Any]]:
        return [f.model_dump(mode="json") for f in findings if f.evidence_level == level]

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "tool": {"name": "outagedna", "version": __version__},
        "assumptions": {
            "istio_defaults_version": istio_defaults.ISTIO_VERSION,
            "mesh_config_supplied": False,
        },
        "disclaimer": DISCLAIMER,
        "summary": summary_counts(findings),
        "findings": by(EvidenceLevel.STATIC),
        "simulation_results": by(EvidenceLevel.SIMULATED),
        "experiment_results": by(EvidenceLevel.MEASURED),
    }


def render_json(findings: list[Finding]) -> str:
    return json.dumps(to_dict(findings), indent=2, sort_keys=True)
