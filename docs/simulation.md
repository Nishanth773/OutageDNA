# Simulation

`outagedna simulate` and `outagedna analyze --simulate` run a deterministic
failure-scenario model over the service graph. The results have evidence level
**simulated**. They are arithmetic under stated assumptions: not a traffic prediction, not
a measurement, and not proof that a failure will occur.

Simulated results always sit in their own section (`simulation_results` in JSON). They do
not change the static findings, the summary counts or the exit code.

## Scenarios

For every service that is not an entrypoint, and not in a call cycle, the model makes that
service fail in two ways:

- **error**: it fails fast with an HTTP error status, 503 unless `--status` says otherwise.
- **hang**: it accepts requests and never answers.

For each scenario it reports:

- **load** on every service, in requests per user request, healthy vs under failure;
- for each entrypoint, whether user requests fail and how much longer they take
  (`unbounded` / JSON `null` when nothing ends the wait).

## Model

Processed bottom-up (failure and delay) and then top-down (load) over the call graph:

- A call `u -> w` is *affected* when `w` fails, or answers late beyond the call's
  `perTryTimeout`, route `timeout` or `appTimeout`. An affected call is retried by every application
  retry, and by mesh retries as follows:
  - in an **error** scenario, mesh retries count only if the call's `retryOn` covers the
    status: `5xx` (500-599), `gateway-error` (502, 503, 504), `retriable-4xx` (409) or the
    code itself, such as `503`. `connect-failure`, `refused-stream` and `reset` need a
    missing response, and `unavailable` and `cancelled` are gRPC statuses, so they never
    retry an HTTP error response. Istio's mesh-wide default (used where no VirtualService
    sets `retries`) names `retriable-status-codes` but lists no codes, so it retries no
    HTTP error. Services that fail because of the failure are assumed to answer with the
    same status;
  - in a **hang** scenario every mesh retry is counted (worst case), with these limits:
  - each mesh try lasts `min(time until w fails, perTryTimeout)`; with no
    `perTryTimeout`, Istio uses the route timeout per try;
  - a route timeout caps all mesh tries together: at most `ceil(timeout / try time)`
    tries fit, and the call ends at the timeout;
  - `appTimeout` caps each application try, mesh tries included, the way the route
    timeout does; when the application gives up, the mesh is assumed to stop that try;
  - application retries (`appRetries`) repeat the whole mesh call.
- `u` fails when an affected **hard** call fails. Soft calls fall back, so they do not fail
  `u`, but `u` still waits for them first.
- `u`'s added delay is the sum of the durations of its affected calls (calls are assumed
  sequential).
- Load: each entrypoint gets 1 request; every service makes each call once per request it
  receives; an affected call sends `attempts` requests instead of 1.

The full list of assumptions is printed with every result and stored in the report under
`assumptions.simulation_assumptions`. The main simplifications are: a fast failure is one
HTTP status that spreads unchanged to callers; for hangs every retry policy is assumed to
retry; retry backoff, connection pools, circuit breaking, outlier detection and queueing
are not modelled. A cluster's MeshConfig can override Istio's default retry policy, which
OutageDNA cannot see offline.

### Checked against a sandbox

On 2026-12-21 the `shop-risky` example ran in a local kind cluster (Istio 1.32.2) with
inventory replaced by a server answering 503, 20 user requests each:

| Setup | Measured per user request | Model before this check | Model now |
| --- | --- | --- | --- |
| Example as shipped | 13 | 45 | 13 |
| Plus a VirtualService on inventory: `attempts: 2`, `retryOn: 5xx` | 39 | 45 | 39 |

The checkout sidecar's Envoy route for inventory showed `retryOn:
connect-failure,refused-stream,unavailable,cancelled,retriable-status-codes` with no
retriable status codes, which is why the default policy did not retry.

## Simulated findings

| Rule | Fires when | Severity | Confidence |
| --- | --- | --- | --- |
| `ODNA-SIM001` Load grows under failure | In an **error** scenario, the service whose load grows most grows by >= `amplification_medium` (9x) | medium; high at >= `amplification_high` (27x) | medium; low if a call's route policy is uncertain |
| `ODNA-SIM002` Unbounded wait | In a **hang** scenario, an entrypoint never answers | high | medium; low if a call's route policy is uncertain |

Confidence is never high, because the result depends on the model's assumptions. Both rules
can be switched off with `--disable` or `[rules] disabled` like static rules.

## How it differs from ODNA-R001

R001 is the worst single path: the most requests one user request can turn into at one
service. The simulation adds three things R001 does not have:

- it sums all paths into a service (fan-in),
- it lets failure spread only through hard calls, so retries fire only where calls fail,
- it accounts for timeouts, which cut retries short when a service hangs.

In `examples/shop-risky`, R001 reports 36x to `shop/inventory` through checkout, as a worst
case that assumes every retry policy retries. The simulation shows 2 -> 13 requests (6.5x)
when inventory answers 503, because the checkout -> inventory and catalog paths use Istio's
default retry policy, which does not retry HTTP errors. It also finds that a hanging
`shop/catalog` makes the frontend wait without limit even though that call is soft,
because it has no timeout.
