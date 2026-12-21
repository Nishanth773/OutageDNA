import json

import pytest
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


@pytest.mark.parametrize("example", ["shop-risky", "shop-hardened"])
def test_graph_text(example: str) -> None:
    result = runner.invoke(app, ["graph", *_args(example)])
    assert result.exit_code == 0, result.output
    assert "shop/frontend -> shop/checkout" in result.stdout
    assert "Cycles: none" in result.stdout


def test_graph_json_shape_and_determinism() -> None:
    first = runner.invoke(app, ["graph", *_args("shop-risky"), "--format", "json"])
    second = runner.invoke(app, ["graph", *_args("shop-risky"), "--format", "json"])
    assert first.exit_code == 0
    assert first.stdout == second.stdout
    data = json.loads(first.stdout)
    assert data["schema_version"] == "1"
    edge = next(
        e
        for e in data["edges"]
        if e["target"] == "shop/inventory" and e["source"] == "shop/checkout"
    )
    assert edge["tries"] == 9
    assert edge["timeout"] is None
    assert edge["app_timeout"] is None
    node = next(n for n in data["nodes"] if n["id"] == "shop/inventory")
    assert node["effective_min_replicas"] == 1


def test_graph_dot() -> None:
    result = runner.invoke(app, ["graph", *_args("shop-risky"), "--format", "dot"])
    assert result.exit_code == 0
    assert result.stdout.startswith("digraph outagedna {")
    assert (
        '"shop/frontend" -> "shop/catalog" [label="x3, timeout none", style=dashed];'
        in result.stdout
    )


def test_graph_refuses_inputs_with_errors(tmp_path) -> None:
    root = EXAMPLES / "shop-risky"
    # Manifests without the istio dir are fine, but without k8s the Services are missing.
    result = runner.invoke(
        app, ["graph", "-m", str(root / "istio"), "-d", str(root / "dependencies.yaml")]
    )
    assert result.exit_code == EXIT_INPUT_ERROR
    assert "outagedna validate" in result.output
