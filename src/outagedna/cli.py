"""Command-line entry point.

Keep this module thin: parse arguments, call into the library, render results.
"""

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from outagedna import __version__
from outagedna.ingest.build import build_inventory
from outagedna.ingest.errors import InputError
from outagedna.report.inventory_text import render_inventory

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_INPUT_ERROR = 2

app = typer.Typer(
    name="outagedna",
    help="Detect cascading failure risks in Kubernetes and Istio configuration.",
    no_args_is_help=True,
    add_completion=False,
)


class OutputFormat(StrEnum):
    TEXT = "text"
    JSON = "json"


ManifestsOption = Annotated[
    list[Path],
    typer.Option(
        "--manifests",
        "-m",
        help="Rendered Kubernetes and Istio YAML: files or directories. Repeatable.",
    ),
]
DepsOption = Annotated[
    Path,
    typer.Option("--deps", "-d", help="The dependencies.yaml file describing service calls."),
]


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"outagedna {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """OutageDNA static analysis. Findings are risk indicators, not proof of failure."""


@app.command()
def validate(
    manifests: ManifestsOption,
    deps: DepsOption,
    output: Annotated[
        OutputFormat, typer.Option("--format", "-f", help="Output format.")
    ] = OutputFormat.TEXT,
) -> None:
    """Check the inputs and print what OutageDNA understood from them.

    Exits 2 when an input cannot be read or the dependency file does not match the manifests.
    """
    try:
        inventory = build_inventory(manifests, deps, base=Path.cwd())
    except InputError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(EXIT_INPUT_ERROR) from exc
    if output == OutputFormat.JSON:
        typer.echo(inventory.model_dump_json(indent=2))
    else:
        typer.echo(render_inventory(inventory))
    if inventory.has_errors:
        raise typer.Exit(EXIT_INPUT_ERROR)
