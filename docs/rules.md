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

## Single points of failure

**Blast radius** of a service: every service that reaches it through hard calls only
(its ancestors in the hard-call graph). If a hard dependency fails, its caller fails, so
failure spreads exactly along those calls. **Effective minimum replicas** is the HPA's
`minReplicas` when an HPA targets the workload, otherwise `spec.replicas` (Kubernetes
default 1 when unset).

| Rule | Fires when | Base severity | Adjustment |
| --- | --- | --- | --- |
| `ODNA-S001` Single-replica dependency | An internal service has an effective minimum of 1 replica and a non-empty blast radius, or is an entrypoint | medium | +1 if the blast radius contains an entrypoint (or it is one); +1 more if 2 or more services call it with hard calls |
| `ODNA-S002` No PodDisruptionBudget | A service on a user path with more than 1 replica has no PodDisruptionBudget selecting its pods | low | none |
| `ODNA-S003` No topology spread | A service on a user path with more than 1 replica has no `topologySpreadConstraints` or pod anti-affinity | low | none |
| `ODNA-S004` External hard dependency without fallback | An external service is called with `criticality: hard`, `fallback: none` from a user path | medium | high if one of those calls has no route timeout |

S001 confidence is `medium` when the replica count is the Kubernetes default rather than
set in YAML. S004 confidence is `low` because criticality and fallback come only from the
dependency file. Services whose replica count is unknown (no matching workload) are skipped.

## Planned

- `ODNA-R*` retry storms (Stage 5)
