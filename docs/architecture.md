# Architecture

OutageDNA is a file-only pipeline: `validate`, `graph`, `analyze` and `simulate` read YAML
and never contact a cluster. Only `experiment run` does, behind a safety gate.

```text
rendered YAML + dependencies.yaml
        |
   ingest/        load Kubernetes and Istio kinds, apply pinned Istio 1.32 defaults
        |
   graph/         ServiceGraph over NetworkX; every edge carries its effective policy
        |
   rules/         deterministic rules (ODNA-*)
        |
   incidents/     links findings to public postmortems with a similar mechanism
        |
   report/        text and versioned JSON

   simulation/    failure-scenario model              (evidence: simulated)
   experiments/   sandbox runs in a local cluster     (evidence: measured)
```

`models/` holds the Pydantic models the layers share, and `cli.py` is a thin Typer entry
point.

- Rules: [rules.md](rules.md)
- Incident library: [incidents.md](incidents.md)
- Simulation model and assumptions: [simulation.md](simulation.md)
- Experiments and the safety gate: [experiments.md](experiments.md)
- JSON report schema: [report-schema.json](report-schema.json)
- Design decision on evidence levels: [ADR 0001](adr/0001-deterministic-rules.md)
