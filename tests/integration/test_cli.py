import json

import pytest
from tests.conftest import EXAMPLES
from typer.testing import CliRunner

from outagedna import __version__
from outagedna.cli import EXIT_INPUT_ERROR, app

runner = CliRunner()


def _args(app_name: str) -> list[str]:
    root = EXAMPLES / app_name
    return [
        "-m",
        str(root / "k8s"),
        "-m",
        str(root / "istio"),
        "-d",
        str(root / "dependencies.yaml"),
    ]


def test_version_flag_prints_version_and_exits_zero() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == f"outagedna {__version__}"


def test_no_arguments_shows_help() -> None:
    result = runner.invoke(app, [])
    assert "Usage" in result.output


def test_package_layers_are_importable() -> None:
    import importlib

    for layer in [
        "models",
        "ingest",
        "graph",
        "rules",
        "incidents",
        "report",
        "simulation",
        "experiments",
    ]:
        importlib.import_module(f"outagedna.{layer}")


@pytest.mark.parametrize("example", ["shop-risky", "shop-hardened"])
def test_validate_examples_succeeds(example: str) -> None:
    result = runner.invoke(app, ["validate", *_args(example)])
    assert result.exit_code == 0, result.output
    assert "Notices: none" in result.stdout


def test_validate_text_shows_single_replica_inventory() -> None:
    result = runner.invoke(app, ["validate", *_args("shop-risky")])
    assert "shop/inventory           replicas=1" in result.stdout


def test_validate_json_is_parseable() -> None:
    result = runner.invoke(app, ["validate", *_args("shop-risky"), "--format", "json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert len(data["workloads"]) == 5


def test_validate_output_is_deterministic() -> None:
    first = runner.invoke(app, ["validate", *_args("shop-risky"), "--format", "json"]).stdout
    second = runner.invoke(app, ["validate", *_args("shop-risky"), "--format", "json"]).stdout
    assert first == second


def test_validate_bad_dependency_file_exits_2(tmp_path) -> None:
    bad = tmp_path / "deps.yaml"
    bad.write_text("apiVersion: outagedna.io/v1alpha1\nkind: ServiceDependencies\n")
    root = EXAMPLES / "shop-risky"
    result = runner.invoke(app, ["validate", "-m", str(root / "k8s"), "-d", str(bad)])
    assert result.exit_code == EXIT_INPUT_ERROR
    assert "invalid dependency file" in result.output


def test_validate_missing_manifests_exits_2(tmp_path) -> None:
    root = EXAMPLES / "shop-risky"
    result = runner.invoke(
        app, ["validate", "-m", str(tmp_path / "missing"), "-d", str(root / "dependencies.yaml")]
    )
    assert result.exit_code == EXIT_INPUT_ERROR
