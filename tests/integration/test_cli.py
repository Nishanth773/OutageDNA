from typer.testing import CliRunner

from outagedna import __version__
from outagedna.cli import app

runner = CliRunner()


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
