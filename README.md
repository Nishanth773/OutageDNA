# OutageDNA

Pre-deployment reliability analysis for Kubernetes and Istio. OutageDNA reads rendered
manifests plus a dependency file, builds a service dependency graph and flags retry
storms, single points of failure, and missing timeouts or circuit breakers.

> Findings are configuration risk indicators derived from deterministic rules.
> They do not prove that a failure will occur.

## Status

Stage 5 (retry storms). `outagedna validate` reads the inputs and prints what it
understood; `outagedna graph` prints the service graph with the effective policy on every
call; `outagedna analyze` runs the retry-storm, single-point-of-failure, timeout and
circuit-breaker rules (see [docs/rules.md](docs/rules.md)). Next: reporting polish and
the incident library (Stages 6 and 7).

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

Exit codes: 0 no findings at or above `--fail-on` (or inputs understood, for `validate`),
1 findings found, 2 input error.

### dependencies.yaml

Lists who calls whom, which calls are required (`criticality: hard|soft`), whether a
fallback exists, and retries done in application code (`appRetries`). A call target not
listed under `services` or `externals` is treated as a leaf service in `defaultNamespace`
and must exist as a Kubernetes Service. See `examples/shop-risky/dependencies.yaml`.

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
  simulation/     Stage 8, simulated evidence
  experiments/    Stage 9, sandbox-only measured evidence
```

## Roadmap

0 skeleton, 1 ingest, 2 graph, 3 timeout rules, 4 SPOF rules, 5 retry-storm rules,
6 reporting, 7 incident library (MVP 0.1.0), 8 simulation, 9 sandbox experiments.
