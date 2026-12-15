# OutageDNA

Pre-deployment reliability analysis for Kubernetes and Istio. OutageDNA reads rendered
manifests plus a dependency file, builds a service dependency graph and flags retry
storms, single points of failure, and missing timeouts or circuit breakers.

> Findings are configuration risk indicators derived from deterministic rules.
> They do not prove that a failure will occur.

## Status

Stage 0 (project skeleton). No analysis commands yet.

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
