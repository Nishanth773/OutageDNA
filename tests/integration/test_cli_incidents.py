from typer.testing import CliRunner

from outagedna.cli import EXIT_INPUT_ERROR, app
from outagedna.incidents.library import verified_incidents
from tests.conftest import EXAMPLES

runner = CliRunner()


def test_list_shows_every_verified_incident() -> None:
    result = runner.invoke(app, ["incidents", "list"])
    assert result.exit_code == 0, result.output
    for i in verified_incidents():
        assert i.id in result.stdout


def test_show_prints_source_and_summary() -> None:
    result = runner.invoke(app, ["incidents", "show", "aws-dynamodb-2015-09"])
    assert result.exit_code == 0, result.output
    assert "https://aws.amazon.com/message/5467D2/" in result.stdout
    assert "Mechanism (our summary" in result.stdout


def test_show_unknown_id_is_input_error() -> None:
    result = runner.invoke(app, ["incidents", "show", "nope"])
    assert result.exit_code == EXIT_INPUT_ERROR
    assert "no verified incident" in result.stderr


def _analyze(*extra: str) -> str:
    root = EXAMPLES / "shop-risky"
    result = runner.invoke(
        app,
        [
            "analyze", "-m", str(root / "k8s"), "-m", str(root / "istio"),
            "-d", str(root / "dependencies.yaml"), "--fail-on", "never", *extra,
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    return result.stdout


def test_analyze_text_links_incidents_with_caveat() -> None:
    out = _analyze()
    assert "Similar mechanism described in:" in out
    assert "They do not mean this system will fail the same way." in out


def test_analyze_no_incidents_flag() -> None:
    out = _analyze("--no-incidents")
    assert "Similar mechanism" not in out
    assert "fail the same way" not in out
