# Case study: OutageDNA

OutageDNA is a pre-deployment reliability analysis tool for Kubernetes and Istio. It reads
rendered manifests and a short dependency file, builds a service dependency graph, and flags
configurations that tend to turn one failing service into a wider outage: retry storms,
single points of failure, and missing timeouts or circuit breakers.

Version 0.3.0 is on [PyPI](https://pypi.org/project/outagedna/): `pip install outagedna`.

This page tells the story of the project up to version 0.3.0: what problem it targets, how
it is built, what happened when its predictions were checked against a real cluster and a
real application, and what it still cannot do. Every number below comes from a run recorded
in this repository; where a figure comes from someone else's documentation, it says so.

## The problem

Many large outages are not caused by the first failure but by how the rest of the system
reacts to it. A few recurring mechanisms:

- **Retry storms.** Each layer retries a failing call. Three layers with three tries each
  send up to 27 requests to the service that is already failing.
- **Unbounded waits.** A call with no timeout lets a slow dependency hold the caller's
  threads and connections, so the caller fails too.
- **Single points of failure.** One replica, or one external dependency with no fallback,
  sits on every user path.

These mechanisms are visible in configuration before anything is deployed: Istio
VirtualServices define retries and timeouts, DestinationRules define outlier detection,
Deployments define replicas. But the risk lies in how those settings combine along a call
path, which no single file shows. A reviewer reading one VirtualService cannot see that it
multiplies with retries two hops upstream.

OutageDNA's goal is to make those combined effects visible at review time, with an
explanation and a suggested fix, rather than during an incident.

## Approach

Three principles shaped the design, recorded in
[ADR 0001](adr/0001-deterministic-rules.md):

1. **Deterministic, explainable rules.** Every finding comes from a documented rule
   (`ODNA-*`, see [rules.md](rules.md)) with fixed thresholds. The same input always gives
   the same report, and each finding states which values triggered it.
2. **Evidence levels kept apart.** Static findings, simulated estimates and measured
   sandbox results are separate sections and separate arrays in the JSON report. A
   simulation never changes the summary or the exit code, and a measured number is only
   ever one that a real run produced.
3. **Safety before chaos.** Experiments run only in a disposable local cluster, behind a
   safety gate with no override flag.

## Architecture

A file-only pipeline in Python (Typer, PyYAML, NetworkX, Pydantic, pytest), with
simulation and experiments as separate packages:

```text
rendered YAML + dependencies.yaml
        |
   ingest/        load Kubernetes and Istio kinds, apply pinned Istio 1.32 defaults
        |
   graph/         ServiceGraph over NetworkX; every edge carries its effective policy
        |
   rules/         retry-storm, SPOF, timeout and circuit-breaker rules (ODNA-*)
        |
   incidents/     links findings to public postmortems with a similar mechanism
        |
   report/        text and versioned JSON (docs/report-schema.json)

   simulation/    deterministic failure-scenario model  (evidence: simulated)
   experiments/   sandbox fault runs in a local cluster  (evidence: measured)
```

The supplementary `dependencies.yaml` covers what manifests cannot express: who calls
whom, whether a call is `hard` or `soft`, whether a fallback exists, and retries and
timeouts done in application code (`appRetries`, `appTimeout`), which Istio never sees.

The project was built in small, reviewed stages, each its own pull request: ingest, graph,
timeout rules, SPOF rules, retry-storm rules, reporting, incident library (MVP 0.1.0),
simulation (0.2.0) and sandbox experiments (0.3.0). The test suite currently has 300
passing tests, including golden-report tests for each example.

## What static analysis reports on a risky example

`examples/shop-risky` is a small shop: `frontend -> checkout -> {payment, inventory}`,
`frontend -> catalog -> inventory`, and `payment` calling an external card processor.
`outagedna analyze` on it reports 2 critical, 8 high, 5 medium and 7 low findings,
including:

- `ODNA-R001` Retry amplification 36x to `shop/inventory`, the worst single path if every
  retry policy retries.
- `ODNA-S001` `shop/inventory` runs a single replica and is a hard dependency of two
  services.
- `ODNA-T001` / `ODNA-T002` calls with retries and no timeout at all.

R001 is deliberately a worst case. The interesting question is how close the worst case is
to what actually happens, which is what the simulation and experiments set out to check.

## Finding 1: the simulation was wrong, and a sandbox run showed why

Stage 8 added a simulator that sums all paths into a service, lets failure spread only
through hard calls, and accounts for timeouts. For `shop/inventory` answering HTTP 503, it
predicted **45 requests to inventory per user request** (healthy baseline: 2).

Stage 9 added `outagedna experiment run`, which replaces the target's pods with a small
fault server that answers with an error, sends sequential requests to the entrypoint, and
counts what reaches the fault server. Istio's own fault injection was not used, because
Istio's API documentation states that retries are not enabled when faults are injected on
the client side, so it could never show a retry storm.

On 2026-12-21 the example ran in a local kind cluster with Istio 1.32.2, 20 user requests:

| Setup | Measured per user request | Model before | Model after fix |
| --- | --- | --- | --- |
| Example as shipped | 13 | 45 | 13 |
| Plus a VirtualService on inventory: `attempts: 2`, `retryOn: 5xx` | 39 | 45 | 39 |

The first run's result file records 260 requests reaching inventory for 20 user requests,
all 20 answered 503 at the entrypoint, and `rolled_back: true`.

**Root cause.** The model assumed Istio's default retry policy retries failed requests. The
checkout sidecar's Envoy route showed the default `retryOn` is
`connect-failure,refused-stream,unavailable,cancelled,retriable-status-codes` with *no*
retriable status codes listed, so it does not retry an HTTP 503 at all. The 45 came from
retries that never happen for this kind of error.

**Fix.** The simulator now counts a mesh retry only when the route's `retryOn` covers the
fault status (`5xx`, `gateway-error`, `retriable-4xx` or the code itself), and takes the
status as an input. After the change it predicts 13 for the shipped example and 39 with
the extra retry rule, matching both measurements. Hangs keep the worst-case assumption.

The lesson for the tool: a deterministic model is only as good as its assumptions about
defaults, and a cheap, safe measurement is what exposes a wrong one.

## Finding 2: a real application exposed a silent gap

To check that OutageDNA handles manifests it did not write, it was run on Istio's Bookinfo
sample (Istio 1.32.2 manifests, copied unchanged; see
[examples/bookinfo](../examples/bookinfo/README.md)).

**A silent skip (fixed in PR 11).** `reviews` has three Deployments (v1, v2, v3) behind
one Service. OutageDNA could not assign it a replica count, so every single-point-of-
failure rule skipped it, and the report said nothing about that. A new info rule,
`ODNA-X002`, now names services whose replica count is unknown and why. Replicas are
deliberately not summed, because Istio subset routing can send all traffic to one
version; with `virtual-service-all-v1.yaml`, all traffic goes to `reviews-v1`, which runs
one replica.

**Timeouts in application code (PR 12).** The first Bookinfo simulation said `productpage`
never answers if `reviews` or `ratings` hangs, because no mesh timeout was set. That
overstated the risk: Bookinfo's code sets its own client timeouts (3 s in `productpage`,
10 s in `reviews`). `dependencies.yaml` gained `appTimeout` to declare them. The model now
has `productpage` answer 6 s late without the reviews section (two tries of 3 s). Istio's
fault injection task describes the same 3 s plus one retry budget; that is Istio's own
account, not a measurement made in this project.

**What it flags.** `ODNA-S001` (high): `productpage`, the only entrypoint, runs a single
replica. There are no retry-storm, timeout or circuit-breaker findings, because every
Bookinfo call is soft: the page still renders when details, reviews or ratings fail.

## Safety design for experiments

`experiment run` checks, before changing anything and with no flag to skip:

1. the kube context is named explicitly and is local (`kind-`, `k3d-`, `minikube`,
   `docker-desktop`);
2. the namespace is not a system namespace or `default`;
3. the namespace carries the label `outagedna.io/sandbox=true`.

Every `kubectl` call names its context and namespace, and the target is always scaled back
in a `finally` block. `experiment plan` prints the same steps and manifests without
touching a cluster.

## Limitations

- **Inputs are declared, not observed.** The call graph comes from `dependencies.yaml`.
  If it is wrong or out of date, so are the findings.
- **Route matching and subsets are not evaluated.** Calls whose VirtualService uses
  `match` conditions are marked uncertain (`ODNA-X001`), and the graph cannot differ by
  version (in Bookinfo, `reviews-v1` does not call `ratings`; v2 and v3 do).
- **The model ignores load effects.** Backoff, connection pools, circuit breaking,
  outlier detection and queueing are not simulated.
- **Timeout and circuit-breaker findings have no incident links yet.** The library has no
  entry for those patterns, so only retry-storm and single-point-of-failure findings link
  to a public postmortem.
- **Experiments are narrow.** Only fast HTTP errors are measured (hangs are simulated
  only), only Deployments can be failed, and requests are sequential, so the runs measure
  amplification, not behaviour under concurrency or overload.
- **One sandbox, one version.** The measurements above come from one kind cluster with
  Istio 1.32.2. A different MeshConfig or Istio version can change the default retry
  policy. Experiments are not part of CI.
- **Findings are risk indicators.** They are derived from configuration and do not prove
  that a failure will occur.

## What's next

Useful next steps, in rough order of value: evaluate VirtualService `match` and subset
routing, measure the `hang` failure mode in the sandbox, add sourced
incidents for missing timeouts and circuit breakers, and run OutageDNA against more
real applications to find the next silent gap the way Bookinfo found the last one.
