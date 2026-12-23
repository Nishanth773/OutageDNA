# OutageDNA

[![PyPI](https://img.shields.io/pypi/v/outagedna)](https://pypi.org/project/outagedna/)
[![CI](https://github.com/nishanth773/outagedna/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/nishanth773/outagedna/actions/workflows/ci.yml)

Pre-deployment reliability analysis for Kubernetes and Istio. OutageDNA reads rendered
manifests plus a dependency file, builds a service dependency graph and flags retry
storms, single points of failure, and missing timeouts or circuit breakers.

> Findings are configuration risk indicators derived from deterministic rules.
> They do not prove that a failure will occur.

## Status

Version 0.3.0 (alpha) is on [PyPI](https://pypi.org/project/outagedna/).
`outagedna validate` reads the inputs and prints what it understood;
`outagedna graph` prints the service graph with the effective policy on every
call; `outagedna analyze` runs the retry-storm, single-point-of-failure, timeout and
circuit-breaker rules (see [docs/rules.md](https://github.com/nishanth773/outagedna/blob/main/docs/rules.md)) and links findings to public
postmortems with a similar mechanism (see [docs/incidents.md](https://github.com/nishanth773/outagedna/blob/main/docs/incidents.md)).
`outagedna simulate` estimates load and waiting time when one service fails (see
[docs/simulation.md](https://github.com/nishanth773/outagedna/blob/main/docs/simulation.md)). `outagedna experiment` measures a retry storm
in a disposable local cluster (see [docs/experiments.md](https://github.com/nishanth773/outagedna/blob/main/docs/experiments.md)).

## Install

```bash
pip install outagedna        # Python 3.11 or newer
outagedna --version
```

`outagedna experiment` also needs `kubectl` and a disposable local cluster such as kind;
the other commands only read files.

The commands below use the example apps, which `pip` does not install. To try them, clone
the repository first:

```bash
git clone https://github.com/nishanth773/outagedna && cd outagedna
```

## Usage

```bash
outagedna validate \
  -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml            # add --format json for JSON

outagedna graph \
  -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml --format dot | dot -Tsvg > shop.svg
```

In `graph` text output, `*` marks a value that comes from an Istio or Kubernetes default
rather than your YAML, and `[policy uncertain]` marks calls whose VirtualService uses
`match` conditions, which OutageDNA does not evaluate yet.

Inputs must be rendered YAML (run `helm template` or `kustomize build` first).
Supported kinds: Deployment, StatefulSet, Service, HorizontalPodAutoscaler,
PodDisruptionBudget, Istio VirtualService (HTTP routes) and DestinationRule.
Other kinds are skipped with a notice. Istio defaults are pinned to Istio 1.32
(see `src/outagedna/ingest/istio_defaults.py`).

```bash
outagedna analyze \
  -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml --fail-on high   # --format json, --disable ODNA-T003
```

Findings link to up to two public postmortems that describe a similar mechanism
(`--no-incidents` turns this off). Browse them with `outagedna incidents list` and
`outagedna incidents show <id>`. A link is context, not evidence that your system will
fail the same way.

### Simulation

```bash
outagedna simulate -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml                 # every service, both modes
outagedna simulate ... --fail shop/inventory --mode error  # one scenario in detail
outagedna analyze ... --simulate                           # add a simulated section
```

The simulation is a deterministic model under stated assumptions. Its results are kept
apart from static findings and never change the summary or the exit code.

### Sandbox experiments

```bash
outagedna experiment plan ... --fail shop/inventory          # no cluster access
outagedna experiment run  ... --fail shop/inventory --context kind-outagedna --out r.json
outagedna analyze ... --experiment-results r.json             # measured section
```

`experiment run` refuses any context that is not a local cluster (kind, k3d, minikube,
docker-desktop) and any namespace not labelled `outagedna.io/sandbox=true`, and always
restores the failed service. Never run experiments against production. See
[docs/experiments.md](https://github.com/nishanth773/outagedna/blob/main/docs/experiments.md) for a kind runbook with a demo app.

Exit codes: 0 no findings at or above `--fail-on` (or inputs understood, for `validate`),
1 findings found, 2 input error, 3 experiment refused by the safety gate or failed.

### Configuration and suppressions

Pass `--config outagedna.toml` to `analyze` to change thresholds, disable rules or
suppress specific findings. A suppression needs a written reason; suppressed findings
still appear in the report (in their own section) but do not count toward the summary or
the exit code. Suppressions that match nothing are reported so they can be removed.
See [examples/shop-risky/outagedna.toml](https://github.com/nishanth773/outagedna/blob/main/examples/shop-risky/outagedna.toml).

### JSON report

`analyze --format json` output follows a versioned schema
([docs/report-schema.json](https://github.com/nishanth773/outagedna/blob/main/docs/report-schema.json), also printed by `outagedna schema`).
Static findings, simulation results and experiment results are separate arrays.

### dependencies.yaml

Lists who calls whom, which calls are required (`criticality: hard|soft`), whether a
fallback exists, and retries and timeouts done in application code (`appRetries`, and
`appTimeout` such as `3s` for how long the code waits per try). A call target not
listed under `services` or `externals` is treated as a leaf service in `defaultNamespace`
and must exist as a Kubernetes Service. See `examples/shop-risky/dependencies.yaml`.

For the project story and the results of real runs, see [docs/case-study.md](https://github.com/nishanth773/outagedna/blob/main/docs/case-study.md).

[examples/bookinfo](https://github.com/nishanth773/outagedna/blob/main/examples/bookinfo) runs OutageDNA on Istio's Bookinfo sample, with
what it finds and what it cannot see yet.

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install        # optional

ruff check . && ruff format --check .
mypy
pytest --cov
outagedna --version
```

Requires Python 3.11 or newer.

## Layout

```text
src/outagedna/
  cli.py          Typer entry point (thin)
  models/         Pydantic models only
  ingest/         YAML loading and normalisation
  graph/          ServiceGraph over NetworkX
  rules/          deterministic rules (ODNA-*)
  incidents/      verified postmortem library
  report/         text and JSON output
  simulation/     failure-scenario model, simulated evidence
  experiments/    sandbox-only, measured evidence
```

## Known limits

- The call graph comes from `dependencies.yaml`. If that file is wrong, so are the findings.
- VirtualService `match` conditions and subset routing are not evaluated.
- Timeout and circuit-breaker findings have no incident links yet.
- Hang predictions come from the simulation only. They have not been measured in a real
  cluster; `experiment run` measures fast HTTP errors.

The [case study](https://github.com/nishanth773/outagedna/blob/main/docs/case-study.md#limitations) has the full list.

## Roadmap

All nine planned stages are released: ingest, graph, timeout rules, single-point-of-failure
rules, retry-storm rules, reporting, incident library (0.1.0), simulation (0.2.0) and
sandbox experiments (0.3.0).

Next: evaluate `match` and subset routing, measure hangs in the sandbox, and add sourced
incidents for missing timeouts and circuit breakers.

## License

Apache License 2.0. See [LICENSE](https://github.com/nishanth773/outagedna/blob/main/LICENSE).
