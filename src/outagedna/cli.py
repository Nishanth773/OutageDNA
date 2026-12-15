"""Command-line entry point.

Keep this module thin: parse arguments, call into the library, render results.
Analysis commands (validate, graph, analyze, incidents) arrive in later stages.
"""

from typing import Annotated

import typer

from outagedna import __version__

app = typer.Typer(
    name="outagedna",
    help="Detect cascading failure risks in Kubernetes and Istio configuration.",
    no_args_is_help=True,
    add_completion=False,
)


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
