import json
from pathlib import Path

import yaml
from typer.testing import CliRunner

from outagedna.cli import EXIT_EXPERIMENT_FAILED, EXIT_INPUT_ERROR, app
from outagedna.models.experiment import ExperimentResult
from tests.conftest import EXAMPLES

runner = CliRunner()
ROOT = EXAMPLES / "shop-risky"
ARGS = ["-m", str(ROOT / "k8s"), "-m", str(ROOT / "istio"), "-d", str(ROOT / "dependencies.yaml")]


def test_plan_needs_no_cluster_and_states_the_gate() -> None:
    result = runner.invoke(app, ["experiment", "plan", *ARGS, "--fail", "shop/inventory"])
    assert result.exit_code == 0, result.output
    assert "Simulation predicts 13 requests" in result.stdout
    assert "outagedna.io/sandbox=true" in result.stdout


def test_demo_manifests_are_valid_yaml() -> None:
    result = runner.invoke(app, ["experiment", "demo-manifests", *ARGS])
    assert result.exit_code == 0, result.output
    kinds = [d["kind"] for d in yaml.safe_load_all(result.stdout)]
    assert kinds.count("Deployment") == 5


def test_run_refuses_a_non_local_context(tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    result = runner.invoke(
        app,
        ["experiment", "run", *ARGS, "--fail", "shop/inventory", "--context", "prod",
         "--out", str(out)],
    )  # fmt: skip
    assert result.exit_code == EXIT_EXPERIMENT_FAILED
    assert "refused" in result.stderr
    assert not out.exists()


def _synthetic_result(tmp_path: Path, received: int) -> Path:
    # A synthetic fixture for testing the report path. It is not a real measurement.
    result = ExperimentResult(
        tool_version="test",
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:01:00+00:00",
        context="kind-test",
        namespace="shop",
        failed_service="shop/inventory",
        fault_status=503,
        entrypoint="shop/frontend",
        requests_sent=10,
        entry_statuses={"503": 10},
        target_requests_received=received,
        simulated_baseline=2,
        simulated_under_failure=45,
        rolled_back=True,
        notes=["synthetic test fixture"],
    )
    path = tmp_path / "result.json"
    path.write_text(result.model_dump_json())
    return path


def test_analyze_puts_measured_results_in_their_own_section(tmp_path: Path) -> None:
    path = _synthetic_result(tmp_path, received=300)  # 30 per request, 15x baseline
    base = ["analyze", *ARGS, "--format", "json", "--fail-on", "never"]
    plain = json.loads(runner.invoke(app, base).stdout)
    data = json.loads(runner.invoke(app, [*base, "--experiment-results", str(path)]).stdout)
    assert data["findings"] == plain["findings"] and data["summary"] == plain["summary"]
    (f,) = data["experiment_results"]
    assert f["rule_id"] == "ODNA-EXP001" and f["evidence_level"] == "measured"
    assert f["severity"] == "medium"
    assert f["metrics"]["measured_per_request"] == 30


def test_analyze_text_shows_experiment_section(tmp_path: Path) -> None:
    path = _synthetic_result(tmp_path, received=20)  # 2 per request: no growth
    out = runner.invoke(
        app, ["analyze", *ARGS, "--fail-on", "never", "--experiment-results", str(path)]
    ).stdout
    assert "EXPERIMENT RESULTS  (measured in a sandbox cluster" in out
    assert "[INFO] ODNA-EXP001" in out
    assert "(sandbox run)" in out


def test_analyze_rejects_bad_result_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    result = runner.invoke(app, ["analyze", *ARGS, "--experiment-results", str(bad)])
    assert result.exit_code == EXIT_INPUT_ERROR
