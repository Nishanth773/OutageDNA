# OutageDNA rules

Every rule is deterministic: the same inputs always give the same findings. Findings are
**static** risk indicators from configuration. They do not prove that a failure will occur.

Terms used below:

- **User path**: a hard call whose caller is reachable from an entrypoint through hard calls
  only. Soft calls (with a fallback) do not carry failure to users.
- **Explicit retries**: a `retries` block on the VirtualService route with `attempts > 0`, or
  `appRetries` in `dependencies.yaml`. Istio's mesh default (2 retries on connection
  failures) is recorded on the edge but is not counted as explicit.
- **Confidence**: `high` when every input was explicit in YAML, `medium` when a documented
  Istio default was assumed, `low` when the policy is uncertain.
- **Severity**: `info`, `low`, `medium`, `high`, `critical`. Base severity and each
  escalation are reported with the finding.

## Missing timeouts and circuit breakers

| Rule | Fires when | Base severity | Adjustment |
| --- | --- | --- | --- |
| `ODNA-T001` No route timeout | A user-path call has no route `timeout` (set on the route, or Istio's default of none) | medium | high if the call has explicit retries |
| `ODNA-T002` Retries without any timeout | Explicit mesh retries, no `perTryTimeout` and no route `timeout` (any call) | high | none |
| `ODNA-T003` No outlier detection | A user-path call whose DestinationRule is missing or has no `outlierDetection` | medium | low if the target has an effective minimum of 1 replica (ejection has nothing to fail over to) |
| `ODNA-T004` Timeout inversion | For X -> A -> B on user paths, A -> B's worst-case latency is longer than X -> A's route timeout | medium | none; skipped when A -> B is unbounded (T001 covers it) |
| `ODNA-X001` Not analysed | The route policy depends on `match` conditions OutageDNA does not evaluate | info | none; T rules are skipped for that call |

Worst-case latency of a call is `timeout x (1 + appRetries)` when a route timeout is set,
otherwise `perTryTimeout x tries`, otherwise unbounded.

## Planned

- `ODNA-S*` single points of failure (Stage 4)
- `ODNA-R*` retry storms (Stage 5)
