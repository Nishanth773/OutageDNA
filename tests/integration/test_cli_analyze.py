import json

from typer.testing import CliRunner

from outagedna.cli import EXIT_FINDINGS, EXIT_INPUT_ERROR, app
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


def _json(name: str, *extra: str) -> dict:
    result = runner.invoke(
        app, ["analyze", *_args(name), "--format", "json", "--fail-on", "never", *extra]
    )
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def test_risky_findings_match_hand_derived_expectations() -> None:
    # Derived by hand from docs/rules.md and the shop-risky YAML before running the code.
    data = _json("shop-risky")
    got = sorted((f["rule_id"], f["severity"], *f["affected_services"]) for f in data["findings"])
    assert got == sorted(
        [
            ("ODNA-T001", "high", "shop/frontend", "shop/checkout"),
            ("ODNA-T001", "high", "shop/checkout", "shop/payment"),
            ("ODNA-T001", "high", "shop/checkout", "shop/inventory"),
            ("ODNA-T002", "high", "shop/checkout", "shop/payment"),
            ("ODNA-T003", "medium", "shop/frontend", "shop/checkout"),
            ("ODNA-T003", "medium", "shop/checkout", "shop/payment"),
            ("ODNA-T003", "medium", "shop/payment", "ext/card-processor"),
            ("ODNA-T003", "low", "shop/checkout", "shop/inventory"),
            # inventory: 1 replica, hard dependency of checkout and catalog, reaches frontend.
            (
                "ODNA-S001",
                "critical",
                "shop/inventory",
                "shop/catalog",
                "shop/checkout",
                "shop/frontend",
            ),
            ("ODNA-S002", "low", "shop/frontend"),
            ("ODNA-S002", "low", "shop/checkout"),
            ("ODNA-S002", "low", "shop/payment"),
            ("ODNA-S003", "low", "shop/frontend"),
            ("ODNA-S003", "low", "shop/checkout"),
            ("ODNA-S003", "low", "shop/payment"),
            ("ODNA-S004", "medium", "ext/card-processor", "shop/payment"),
            # Amplification: frontend->checkout 4 x checkout->payment 4 x payment->card 3 = 48,
            # 4 x 4 = 16 to payment, and 4 x (3 mesh default x 3 app) = 36 to inventory.
            (
                "ODNA-R001",
                "high",
                "shop/frontend",
                "shop/checkout",
                "shop/payment",
                "ext/card-processor",
            ),
            ("ODNA-R001", "medium", "shop/frontend", "shop/checkout", "shop/payment"),
            ("ODNA-R001", "critical", "shop/frontend", "shop/checkout", "shop/inventory"),
            ("ODNA-R003", "high", "shop/frontend", "shop/checkout"),
            ("ODNA-R003", "high", "shop/checkout", "shop/payment"),
            ("ODNA-R003", "high", "shop/payment", "ext/card-processor"),
        ]
    )
    assert all(f["evidence_level"] == "static" for f in data["findings"])
    assert data["simulation_results"] == [] and data["experiment_results"] == []
    assert "do not prove" in data["disclaimer"]


def test_hardened_example_has_no_findings() -> None:
    assert _json("shop-hardened")["findings"] == []


def test_fail_on_threshold_sets_exit_code() -> None:
    assert runner.invoke(app, ["analyze", *_args("shop-risky")]).exit_code == EXIT_FINDINGS
    assert (
        runner.invoke(app, ["analyze", *_args("shop-risky"), "--fail-on", "critical"]).exit_code
        == EXIT_FINDINGS  # inventory is a critical single point of failure
    )
    assert (
        runner.invoke(app, ["analyze", *_args("shop-risky"), "--fail-on", "never"]).exit_code == 0
    )
    assert (
        runner.invoke(app, ["analyze", *_args("shop-hardened"), "--fail-on", "low"]).exit_code == 0
    )


def test_disable_rule() -> None:
    data = _json("shop-risky", "--disable", "ODNA-T003")
    assert "ODNA-T003" not in {f["rule_id"] for f in data["findings"]}


def test_text_report_separates_evidence_levels() -> None:
    out = runner.invoke(app, ["analyze", *_args("shop-risky"), "--fail-on", "never"]).stdout
    assert "STATIC FINDINGS" in out
    assert "SIMULATION RESULTS   not run" in out
    assert "EXPERIMENT RESULTS   none" in out
    assert (
        out.index("[CRITICAL]") < out.index("[HIGH]") < out.index("[MEDIUM]") < out.index("[LOW]")
    )


def test_json_output_is_deterministic() -> None:
    assert _json("shop-risky") == _json("shop-risky")


def test_input_errors_exit_2() -> None:
    root = EXAMPLES / "shop-risky"
    result = runner.invoke(
        app, ["analyze", "-m", str(root / "istio"), "-d", str(root / "dependencies.yaml")]
    )
    assert result.exit_code == EXIT_INPUT_ERROR


def test_amplification_metric_for_card_processor() -> None:
    data = _json("shop-risky")
    (r001,) = [
        f
        for f in data["findings"]
        if f["rule_id"] == "ODNA-R001" and f["affected_services"][-1] == "ext/card-processor"
    ]
    assert r001["metrics"]["amplification"] == 48
    assert r001["metrics"]["path_tries"] == [4, 4, 3]
