"""Command-line entry point.

Keep this module thin: parse arguments, call into the library, render results.
"""

import json
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from outagedna import __version__
from outagedna.config import load_config
from outagedna.graph.builder import build_graph
from outagedna.incidents import library as incident_library
from outagedna.ingest.build import build_inventory
from outagedna.ingest.errors import InputError
from outagedna.models.findings import Severity
from outagedna.models.inventory import Inventory
from outagedna.models.report import Report
from outagedna.report import findings as findings_report
from outagedna.report import simulation_text
from outagedna.report.graph_render import render_dot, render_json, render_text
from outagedna.report.inventory_text import render_inventory
from outagedna.rules.base import run_rules
from outagedna.rules.registry import ALL_RULES
from outagedna.simulation import model as sim_model
from outagedna.simulation.findings import simulation_findings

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


class GraphFormat(StrEnum):
    TEXT = "text"
    JSON = "json"
    DOT = "dot"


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


class FailOn(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
    NEVER = "never"


def _load(manifests: list[Path], deps: Path) -> Inventory:
    try:
        return build_inventory(manifests, deps, base=Path.cwd())
    except InputError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(EXIT_INPUT_ERROR) from exc


def _load_clean(manifests: list[Path], deps: Path) -> Inventory:
    inventory = _load(manifests, deps)
    if inventory.has_errors:
        typer.echo("error: inputs have errors; run `outagedna validate` for details", err=True)
        raise typer.Exit(EXIT_INPUT_ERROR)
    return inventory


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
    inventory = _load(manifests, deps)
    if output == OutputFormat.JSON:
        typer.echo(inventory.model_dump_json(indent=2))
    else:
        typer.echo(render_inventory(inventory))
    if inventory.has_errors:
        raise typer.Exit(EXIT_INPUT_ERROR)


@app.command()
def graph(
    manifests: ManifestsOption,
    deps: DepsOption,
    output: Annotated[
        GraphFormat, typer.Option("--format", "-f", help="Output format.")
    ] = GraphFormat.TEXT,
) -> None:
    """Print the service dependency graph with the policy on every call.

    Exits 2 on input errors, like `validate`. Run `validate` to see ingest notices.
    """
    inventory = _load_clean(manifests, deps)
    service_graph = build_graph(inventory)
    renderers = {
        GraphFormat.TEXT: render_text,
        GraphFormat.JSON: render_json,
        GraphFormat.DOT: render_dot,
    }
    typer.echo(renderers[output](service_graph))


@app.command()
def analyze(
    manifests: ManifestsOption,
    deps: DepsOption,
    output: Annotated[
        OutputFormat, typer.Option("--format", "-f", help="Output format.")
    ] = OutputFormat.TEXT,
    fail_on: Annotated[
        FailOn,
        typer.Option("--fail-on", help="Exit 1 if any finding is at or above this severity."),
    ] = FailOn.HIGH,
    disable: Annotated[
        list[str] | None,
        typer.Option("--disable", help="Rule id to skip, e.g. ODNA-T003. Repeatable."),
    ] = None,
    config_path: Annotated[
        Path | None,
        typer.Option(
            "--config", "-c", help="outagedna.toml with thresholds, disabled rules, suppressions."
        ),
    ] = None,
    simulate_failures: Annotated[
        bool,
        typer.Option(
            "--simulate",
            help="Also run the failure-scenario model (results are estimates, kept separate).",
        ),
    ] = False,
    with_incidents: Annotated[
        bool,
        typer.Option(
            "--incidents/--no-incidents",
            help="Link findings to public postmortems with a similar mechanism.",
        ),
    ] = True,
) -> None:
    """Run the deterministic rules and report risk indicators.

    Exit codes: 0 no findings at or above --fail-on, 1 findings found, 2 input error.
    """
    try:
        settings = load_config(config_path)
    except InputError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(EXIT_INPUT_ERROR) from exc
    inventory = _load_clean(manifests, deps)
    service_graph = build_graph(inventory)
    config = settings.rule_config(disable)
    results = run_rules(service_graph, ALL_RULES, config)
    assumptions: tuple[str, ...] = ()
    if simulate_failures:
        results += simulation_findings(service_graph, config)
        assumptions = sim_model.ASSUMPTIONS
    report = findings_report.build_report(
        results,
        config,
        settings.suppressions,
        incidents=None if with_incidents else [],
        simulation_assumptions=assumptions,
    )
    if output == OutputFormat.JSON:
        typer.echo(findings_report.render_json(report))
    else:
        label = inventory.dependencies_source.rsplit("/", 1)[0] or "."
        typer.echo(findings_report.render_text(report, label))
    if fail_on != FailOn.NEVER:
        threshold = Severity(fail_on.value)
        if any(f.severity >= threshold for f in report.findings):
            raise typer.Exit(EXIT_FINDINGS)


class ModeChoice(StrEnum):
    ERROR = "error"
    HANG = "hang"
    BOTH = "both"


@app.command()
def simulate(
    manifests: ManifestsOption,
    deps: DepsOption,
    fail: Annotated[
        str | None,
        typer.Option("--fail", help="Service id to fail, e.g. shop/inventory. Default: each."),
    ] = None,
    mode: Annotated[
        ModeChoice, typer.Option("--mode", help="How the service fails.")
    ] = ModeChoice.BOTH,
    output: Annotated[
        OutputFormat, typer.Option("--format", "-f", help="Output format.")
    ] = OutputFormat.TEXT,
) -> None:
    """Estimate load and waiting time when one service fails (a model, not a measurement).

    Exits 0 after printing results, or 2 on input errors or an unknown service.
    """
    inventory = _load_clean(manifests, deps)
    service_graph = build_graph(inventory)
    modes = (
        list(sim_model.FailureMode)
        if mode == ModeChoice.BOTH
        else [sim_model.FailureMode(mode.value)]
    )
    if fail is None:
        results = [s for s in sim_model.scenarios(service_graph) if s.mode in modes]
    else:
        known = {n.id for n in service_graph.nodes()}
        if fail not in known:
            typer.echo(
                f"error: unknown service {fail!r}; known: {', '.join(sorted(known))}", err=True
            )
            raise typer.Exit(EXIT_INPUT_ERROR)
        results = [sim_model.simulate(service_graph, fail, m) for m in modes]
    if output == OutputFormat.JSON:
        typer.echo(simulation_text.render_json(results))
    elif fail is None:
        typer.echo(simulation_text.render_summary(results))
    else:
        typer.echo(simulation_text.render_detail(results))


@app.command()
def schema() -> None:
    """Print the JSON schema of the `analyze --format json` report."""
    typer.echo(json.dumps(Report.model_json_schema(), indent=2, sort_keys=True))


incidents_app = typer.Typer(
    help="Browse the library of public postmortems that findings link to.",
    no_args_is_help=True,
)
app.add_typer(incidents_app, name="incidents")


@incidents_app.command("list")
def incidents_list() -> None:
    """List the verified incidents, newest first."""
    for i in sorted(incident_library.verified_incidents(), key=lambda i: i.date, reverse=True):
        patterns = ",".join(p.value for p in i.patterns)
        typer.echo(f"{i.id:<30} {i.date.isoformat()}  {patterns:<12} {i.title}")


@incidents_app.command("show")
def incidents_show(incident_id: Annotated[str, typer.Argument(help="Incident id.")]) -> None:
    """Show one incident: mechanism, contributing factors, reported mitigations, source."""
    incident = next((i for i in incident_library.verified_incidents() if i.id == incident_id), None)
    if incident is None:
        typer.echo(f"error: no verified incident {incident_id!r}; see `incidents list`", err=True)
        raise typer.Exit(EXIT_INPUT_ERROR)
    lines = [
        f"{incident.title}",
        f"{incident.organization}, {incident.date.isoformat()}",
        f"Source ({incident.source.kind.value}): {incident.source.url}",
        f"Patterns: {', '.join(p.value for p in incident.patterns)}",
    ]
    if incident.outagedna_rules:
        lines.append(f"Related rules: {', '.join(incident.outagedna_rules)}")
    lines += ["", "Mechanism (our summary; read the source for the full account):"]
    lines.append(f"  {incident.mechanism}")
    for heading, items in [
        ("Contributing factors", incident.contributing_factors),
        ("Mitigations reported", incident.mitigations_reported),
    ]:
        if items:
            lines += ["", f"{heading}:", *(f"  - {item}" for item in items)]
    typer.echo("\n".join(lines))
