# ADR 0001: Deterministic rules and separated evidence levels

- Status: Accepted
- Date: 2026-12-15

## Context

OutageDNA warns about cascading failure risks before deployment. Users must be
able to trust, reproduce and explain every warning. Static configuration alone
cannot show that a failure will happen.

## Decision

1. Risk is decided only by deterministic rules with stable ids (ODNA-R, ODNA-S,
   ODNA-T, ODNA-X), fixed documented thresholds and pure-function implementations.
   No LLM or other non-deterministic component decides whether a configuration is risky.
2. Every result carries one evidence level, each with its own type and report section:
   - `static`: configuration matches a risk rule.
   - `simulated`: a model predicts an effect under stated assumptions.
   - `measured`: an experiment in a sandbox cluster observed an effect.
3. Static findings are worded as risk indicators. They never claim a proven vulnerability.
4. Inputs the tool cannot evaluate are reported as "not analysed" rather than guessed.
5. Experiments run only in a sandbox cluster that passes a safety gate. Never production.

## Consequences

- Identical inputs give byte-identical reports, which enables golden-file tests and CI use.
- Some real risks will be missed (application retries not declared, unsupported Istio
  features). These are documented limitations, not silent assumptions.
- Simulation and experiment code live in separate packages that the analyser never imports.
