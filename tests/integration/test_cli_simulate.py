import json

from typer.testing import CliRunner

from outagedna.cli import EXIT_INPUT_ERROR, app
from tests.conftest import EXAMPLES

runner = CliRunner()


def _args(name: str) -> list[str]:
    root = EXAMPLES / name
    return [
        "-m",
        str(root / "k8s"),
        "-m",
        str(root / "istio"),
        "-d",
        str(root / "dependencies.yaml"),
    ]


def test_summary_lists_every_scenario() -> None:
    result = runner.invoke(app, ["simulate", *_args("shop-risky")])
    assert result.exit_code == 0, result.output
    assert "not measurements" in result.stdout
    assert "shop/inventory           error  shop/inventory 22.5x" in result.stdout


def test_detail_json_matches_hand_derivation() -> None:
    result = runner.invoke(
        app,
        ["simulate", *_args("shop-risky"), "--fail", "shop/inventory", "--mode", "error",
         "--format", "json"],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["evidence_level"] == "simulated"
    (scenario,) = data["scenarios"]
    loads = {x["service"]: (x["healthy"], x["under_failure"]) for x in scenario["loads"]}
    # frontend -> checkout 4 tries (checkout fails); checkout -> inventory 3 mesh x 3 app = 9:
    # 36. frontend -> catalog (soft, catalog fails) 3 tries; catalog -> inventory 3: 9.
    # Healthy inventory load: 1 via checkout + 1 via catalog = 2.
    assert loads["shop/inventory"] == (2, 45)
    assert loads["shop/payment"] == (1, 4)
    assert scenario["entrypoints"]["shop/frontend"] == {"fails": True, "seconds": 0.0}


def test_hang_reports_unbounded_wait_as_null() -> None:
    result = runner.invoke(
        app,
        ["simulate", *_args("shop-risky"), "--fail", "shop/catalog", "--mode", "hang",
         "--format", "json"],
    )  # fmt: skip
    entry = json.loads(result.stdout)["scenarios"][0]["entrypoints"]["shop/frontend"]
    # frontend -> catalog is soft with no timeout: no failure, but no answer either.
    assert entry == {"fails": False, "seconds": None}


def test_unknown_service_is_input_error() -> None:
    result = runner.invoke(app, ["simulate", *_args("shop-risky"), "--fail", "shop/nope"])
    assert result.exit_code == EXIT_INPUT_ERROR
    assert "unknown service" in result.stderr


def test_analyze_simulate_keeps_results_separate_from_static() -> None:
    base = ["analyze", *_args("shop-risky"), "--format", "json", "--fail-on", "never"]
    plain = json.loads(runner.invoke(app, base).stdout)
    sim = json.loads(runner.invoke(app, [*base, "--simulate"]).stdout)
    assert sim["findings"] == plain["findings"]
    assert sim["summary"] == plain["summary"]
    assert (
        plain["simulation_results"] == [] and plain["assumptions"]["simulation_assumptions"] == []
    )
    assert sim["assumptions"]["simulation_assumptions"]
    got = sorted((f["rule_id"], f["metrics"]["failed_service"]) for f in sim["simulation_results"])
    assert got == [
        ("ODNA-SIM001", "ext/card-processor"),  # 48x
        ("ODNA-SIM001", "shop/inventory"),  # 22.5x
        ("ODNA-SIM001", "shop/payment"),  # 16x
        ("ODNA-SIM002", "shop/catalog"),  # soft call without timeout
        ("ODNA-SIM002", "shop/inventory"),  # via catalog
    ]
    assert all(f["evidence_level"] == "simulated" for f in sim["simulation_results"])


def test_analyze_simulate_does_not_change_exit_code() -> None:
    args = ["analyze", *_args("shop-hardened"), "--fail-on", "low", "--simulate"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "SIMULATION RESULTS  (model estimates" in result.stdout
