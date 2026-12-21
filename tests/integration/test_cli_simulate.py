import json
from pathlib import Path

from typer.testing import CliRunner

from outagedna.cli import EXIT_INPUT_ERROR, app
from tests.conftest import EXAMPLES

runner = CliRunner()

INVENTORY_5XX_VS = """\
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata:
  name: inventory
  namespace: shop
spec:
  hosts: [inventory]
  http:
    - route:
        - destination: {host: inventory}
      retries:
        attempts: 2
        retryOn: 5xx
"""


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
    assert "shop/inventory           error  shop/inventory 6.5x" in result.stdout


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
    # The failure answers 503. frontend -> checkout retries 5xx: 4 tries. checkout ->
    # inventory has only Istio's mesh default, which retries no HTTP status: 1 mesh x 3 app
    # = 3, so 12 via checkout. frontend -> catalog (soft) and catalog -> inventory use the
    # mesh default too: 1 x 1 = 1. Total 13, as measured in a kind sandbox on 2026-12-21
    # (260 requests for 20 user requests). Healthy: 1 via checkout + 1 via catalog = 2.
    assert scenario["error_status"] == 503
    assert loads["shop/inventory"] == (2, 13)
    assert loads["shop/payment"] == (1, 4)
    assert scenario["entrypoints"]["shop/frontend"] == {"fails": True, "seconds": 0.0}


def _inventory_error_load(extra: list[str]) -> float:
    result = runner.invoke(
        app,
        ["simulate", *_args("shop-risky"), "--fail", "shop/inventory", "--mode", "error",
         "--format", "json", *extra],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    loads = json.loads(result.stdout)["scenarios"][0]["loads"]
    return next(x["under_failure"] for x in loads if x["service"] == "shop/inventory")


def test_status_not_covered_by_any_retry_on_leaves_only_app_retries() -> None:
    # 409 is not 5xx and no route lists it: frontend -> checkout 1 try, checkout ->
    # inventory 1 mesh x 3 app = 3; catalog path 1. Total 4.
    assert _inventory_error_load(["--status", "409"]) == 4


def test_explicit_5xx_policy_on_inventory_is_counted(tmp_path: Path) -> None:
    # Add a VirtualService for inventory: attempts 2, retryOn 5xx. checkout -> inventory
    # becomes 3 mesh x 3 app = 9, so 36 via checkout; frontend -> catalog still 1 try
    # (mesh default), catalog -> inventory 3: 3. Total 39, as measured in a kind sandbox
    # on 2026-12-21 with the same VirtualService applied (780 for 20 user requests).
    (tmp_path / "inventory-vs.yaml").write_text(INVENTORY_5XX_VS, encoding="utf-8")
    assert _inventory_error_load(["-m", str(tmp_path)]) == 39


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
        # card-processor's 503 is not retried by its VirtualService's default retryOn, so
        # the peak is payment: 4 frontend tries x 4 checkout tries = 16x.
        ("ODNA-SIM001", "ext/card-processor"),  # 16x on shop/payment
        # shop/inventory error is 6.5x (13 / 2), below the 9x threshold: no SIM001.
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
