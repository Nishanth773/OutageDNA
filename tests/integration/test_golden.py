"""Golden-file tests: the full JSON report for each example must not change by accident.

To accept an intended change, run:
    OUTAGEDNA_UPDATE_GOLDEN=1 pytest tests/integration/test_golden.py
and review the diff of tests/golden/ before committing.
"""

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from outagedna.cli import app
from outagedna.models.report import Report
from tests.conftest import EXAMPLES, REPO_ROOT

GOLDEN = REPO_ROOT / "tests" / "golden"
runner = CliRunner()


def _report(example: str, *extra: str) -> dict:
    root = EXAMPLES / example
    result = runner.invoke(
        app,
        [
            "analyze",
            "-m", str(root / "k8s"),
            "-m", str(root / "istio"),
            "-d", str(root / "dependencies.yaml"),
            "--format", "json",
            "--fail-on", "never",
            *extra,
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    data["tool"]["version"] = "<version>"  # releases must not break goldens
    return data


def _check(name: str, data: dict) -> None:
    path = GOLDEN / f"{name}.json"
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if os.environ.get("OUTAGEDNA_UPDATE_GOLDEN") == "1":
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"missing golden file {path}; run with OUTAGEDNA_UPDATE_GOLDEN=1"
    assert text == path.read_text(encoding="utf-8"), f"{path.name} changed; see module docstring"


@pytest.mark.parametrize("example", ["shop-risky", "shop-hardened", "bookinfo"])
def test_golden_reports(example: str) -> None:
    _check(example, _report(example))


def test_golden_report_with_config() -> None:
    cfg = EXAMPLES / "shop-risky" / "outagedna.toml"
    _check("shop-risky-with-config", _report("shop-risky", "--config", str(cfg)))


def test_reports_validate_against_published_schema() -> None:
    # Parsing back into the model is the schema check that needs no extra dependency.
    for example in ["shop-risky", "shop-hardened", "bookinfo"]:
        Report.model_validate(_report(example))


def test_published_schema_is_current() -> None:
    published = json.loads((REPO_ROOT / "docs" / "report-schema.json").read_text())
    assert published == Report.model_json_schema(), (
        "docs/report-schema.json is stale; regenerate it with "
        "`outagedna schema > docs/report-schema.json`"
    )


def test_text_report_shows_suppressions(tmp_path: Path) -> None:
    root = EXAMPLES / "shop-risky"
    out = runner.invoke(
        app,
        [
            "analyze", "-m", str(root / "k8s"), "-m", str(root / "istio"),
            "-d", str(root / "dependencies.yaml"), "--config", str(root / "outagedna.toml"),
            "--fail-on", "never",
        ],
    ).stdout  # fmt: skip
    assert "SUPPRESSED" in out
    assert "reason: Example: provider SLA accepted" in out
    assert "Disabled rules: ODNA-S003" in out


def test_golden_report_with_simulation() -> None:
    _check("shop-risky-simulated", _report("shop-risky", "--simulate"))


def test_hardened_example_has_no_simulated_findings() -> None:
    assert _report("shop-hardened", "--simulate")["simulation_results"] == []
