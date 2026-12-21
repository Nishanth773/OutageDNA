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
| `ODNA-T001` No route timeout | A user-path call has no route `timeout` (set on the route, or Istio's default of none) | medium | one step lower if the call declares `appTimeout` (the caller is bounded in code, but the mesh is not); one step higher if the call has explicit retries |
| `ODNA-T002` Retries without any timeout | Explicit mesh retries, no `perTryTimeout` and no route `timeout` (any call) | high | none |
| `ODNA-T003` No outlier detection | A user-path call whose DestinationRule is missing or has no `outlierDetection` | medium | low if the target has an effective minimum of 1 replica (ejection has nothing to fail over to) |
| `ODNA-T004` Timeout inversion | For X -> A -> B on user paths, A -> B's worst-case latency is longer than X -> A's budget: its route timeout or `appTimeout`, whichever is shorter | medium | none; skipped when A -> B is unbounded (T001 covers it). Confidence medium when the budget comes from `appTimeout` |
| `ODNA-X001` Not analysed | The route policy depends on `match` conditions OutageDNA does not evaluate | info | none; T rules are skipped for that call |

Worst-case latency of a call is `(1 + appRetries) x` the longest one application try can
take: the shortest of the route `timeout`, `perTryTimeout x (1 + mesh attempts)` and
`appTimeout` (from `dependencies.yaml`). With none of them set it is unbounded.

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
dependency file. Services whose replica count is unknown are skipped by the S rules and
reported by `ODNA-X002` instead.

| Rule | Fires when | Base severity | Adjustment |
| --- | --- | --- | --- |
| `ODNA-X002` Replica count unknown | The Kubernetes Service selects no Deployment or StatefulSet, or several (for example versioned Deployments `reviews-v1`, `reviews-v2`). Replicas of several workloads are not added up, because Istio subset routing can send all traffic to one of them | info | none |

## Retry storms

**Tries** on a call = (1 + mesh `retries.attempts`) x (1 + `appRetries`). When a route sets
no `retries`, Istio's mesh default (2 attempts on connection failures) applies.

**Worst-case amplification** to service v: how many requests one request entering at an
entrypoint can become by the time it reaches v.

```text
amp(entrypoint) = 1
amp(v) = max over hard calls u -> v of amp(u) x tries(u -> v)
```

It is computed in one pass over the hard-call graph in topological order, keeping the path
that gave the maximum. Services inside call cycles are left out (see R004). It is a bound
under each call's retry conditions (`retryOn`), not a prediction of traffic; whether that
load overwhelms a service depends on request volume.

| Rule | Fires when | Base severity | Adjustment |
| --- | --- | --- | --- |
| `ODNA-R001` Retry amplification | amp(v) >= 9 | medium; high at >= 27 | +1 if v has an effective minimum of 1 replica |
| `ODNA-R002` Layered retries | Two consecutive user-path calls both have explicit retries, and amp of the far service is below the R001 threshold | medium | none; above the threshold R001 reports the path |
| `ODNA-R003` Retries without a budget | A call has explicit mesh retries, no `connectionPool.http.maxRetries` and no `outlierDetection` | medium | high if the call is on a path R001 reports |
| `ODNA-R004` Retries inside a cycle | Services call each other in a loop and a call in the loop has more than 1 try | high | none; amplification is unbounded |

R001 confidence is `medium` when a hop on the path uses Istio's default retries. Thresholds
are `RuleConfig.amplification_medium` (9) and `amplification_high` (27); they are heuristics,
not limits derived from measurements.
