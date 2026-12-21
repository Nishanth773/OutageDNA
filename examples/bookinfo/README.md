# bookinfo

Istio's [Bookinfo](https://istio.io/latest/docs/examples/bookinfo/) sample, the first
real application OutageDNA was run against. It checks that OutageDNA handles manifests it
did not write: no namespaces, a Service that selects several versioned Deployments,
DestinationRule subsets, a Gateway, and an ingress VirtualService on host `*`.

## Source

`k8s/` and `istio/` are copied unchanged from
[istio/istio 1.32.2](https://github.com/istio/istio/tree/1.32.2/samples/bookinfo)
(Apache License 2.0, Copyright Istio Authors):

| File here | Upstream path |
| --- | --- |
| `k8s/bookinfo.yaml` | `samples/bookinfo/platform/kube/bookinfo.yaml` |
| `istio/destination-rule-all.yaml` | `samples/bookinfo/networking/destination-rule-all.yaml` |
| `istio/virtual-service-all-v1.yaml` | `samples/bookinfo/networking/virtual-service-all-v1.yaml` |
| `istio/bookinfo-gateway.yaml` | `samples/bookinfo/networking/bookinfo-gateway.yaml` |

`dependencies.yaml` is written for OutageDNA from Bookinfo's source code; the comments in it
name the code each call comes from.

## What OutageDNA reports

```bash
outagedna analyze -m examples/bookinfo/k8s -m examples/bookinfo/istio \
  -d examples/bookinfo/dependencies.yaml --simulate
```

- `ODNA-S001` (high): `productpage`, the only entrypoint, runs 1 replica.
- `ODNA-X002` (info): `reviews` has three Deployments (v1, v2, v3) behind one Service, so
  its replica count is unknown and the single-point-of-failure rules skip it. With
  `virtual-service-all-v1.yaml` all traffic goes to `reviews-v1`, which runs 1 replica.
- No retry-storm, timeout or circuit-breaker findings: every Bookinfo call is soft
  (the page still renders when details, reviews or ratings fail), and those rules look
  at hard calls on user paths.
- Simulation: no simulated findings. Bookinfo's code sets its own client timeouts, declared
  with `appTimeout` (3 s in `productpage`, 10 s in `reviews`). If `reviews` or `ratings`
  hangs, the model has `productpage` answer 6 s late without the reviews section (2 tries
  of 3 s); if `details` hangs, 3 s late. Istio's
  [fault injection task](https://istio.io/latest/docs/tasks/traffic-management/fault-injection/)
  describes the same 3 s + 1 retry = 6 s budget, and a page that loads in about 6 seconds
  when ratings is delayed by 7 s. That is Istio's own account, not a measurement made here.
  Without `appTimeout` (OutageDNA 0.3.0) the model reported that `productpage` never
  answers, which overstated the risk.

Other limitations this example shows: subset routing is not evaluated (all traffic to
`reviews-v1` is not visible to the rules), and the call graph cannot differ by version
(`reviews-v1` does not call `ratings`; v2 and v3 do, with timeouts of 10 s and 2.5 s).
