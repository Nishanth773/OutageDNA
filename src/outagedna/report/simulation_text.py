"""Render failure scenarios for `outagedna simulate`."""

import json
import math
from typing import Any

from outagedna.simulation.model import ASSUMPTIONS, ScenarioResult

HEADER = "SIMULATION  (model estimates under the assumptions below, not measurements)"


def _seconds(x: float) -> str:
    return "unbounded" if math.isinf(x) else f"{round(x, 3):g}s"


def _entry_text(s: ScenarioResult) -> str:
    parts = []
    for entry, o in sorted(s.entrypoints.items()):
        if math.isinf(o.seconds):
            text = "never answers"
        elif o.fails:
            text = f"fails after {_seconds(o.seconds)}" if o.seconds else "fails at once"
        else:
            text = f"ok, {_seconds(o.seconds)} slower" if o.seconds else "ok"
        parts.append(f"{entry} {text}")
    return "; ".join(parts) or "-"


def _assumption_lines() -> list[str]:
    return ["Assumptions:", *(f"  - {a}" for a in ASSUMPTIONS)]


def render_summary(results: list[ScenarioResult]) -> str:
    lines = [HEADER, "", *_assumption_lines(), ""]
    lines.append(f"{'FAILED SERVICE':<24} {'MODE':<6} {'PEAK LOAD':<32} ENTRYPOINTS")
    for s in results:
        peak = s.peak()
        peak_text = f"{peak.service} {round(peak.multiplier, 2):g}x" if peak else "-"
        lines.append(f"{s.failed_service:<24} {s.mode.value:<6} {peak_text:<32} {_entry_text(s)}")
    if results and results[0].excluded:
        lines += ["", f"Left out (call cycles): {', '.join(results[0].excluded)}"]
    return "\n".join(lines)


def render_detail(results: list[ScenarioResult]) -> str:
    lines = [HEADER, "", *_assumption_lines()]
    for s in results:
        lines += [
            "",
            f"{s.failed_service} {s.mode.value}"
            + (f" (answers {s.status})" if s.status is not None else ""),
            f"  Failing: {', '.join(sorted(s.failing))}",
            f"  Entrypoints: {_entry_text(s)}",
            f"  {'SERVICE':<24} {'HEALTHY':>8} {'FAILURE':>8} {'CHANGE':>8}",
        ]
        for x in s.loads:
            lines.append(
                f"  {x.service:<24} {x.baseline:>8g} {x.under_failure:>8g} "
                f"{round(x.multiplier, 2):>7g}x"
            )
    return "\n".join(lines)


def _json_seconds(x: float) -> float | None:
    return None if math.isinf(x) else round(x, 6)


def render_json(results: list[ScenarioResult]) -> str:
    data: dict[str, Any] = {
        "evidence_level": "simulated",
        "assumptions": list(ASSUMPTIONS),
        "scenarios": [
            {
                "failed_service": s.failed_service,
                "mode": s.mode.value,
                "error_status": s.status,
                "failing": sorted(s.failing),
                "entrypoints": {
                    e: {"fails": o.fails, "seconds": _json_seconds(o.seconds)}
                    for e, o in sorted(s.entrypoints.items())
                },
                "loads": [
                    {
                        "service": x.service,
                        "healthy": x.baseline,
                        "under_failure": x.under_failure,
                        "multiplier": round(x.multiplier, 6),
                    }
                    for x in s.loads
                ],
                "excluded_cycles": list(s.excluded),
            }
            for s in results
        ],
    }
    return json.dumps(data, indent=2)
