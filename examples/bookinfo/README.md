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
- Simulation (`ODNA-SIM002`, high): if `details`, `reviews` or `ratings` hangs,
  `productpage` never answers. **This overstates the risk.** Bookinfo's code sets its own
  client timeouts (3 s in `productpage`, 2.5 s or 10 s in `reviews`), and
  `dependencies.yaml` has no field for timeouts set in application code yet, so the model
  sees no timeout at all. From the code, the page should answer late with a section
  missing (not measured here).

Other limitations this example shows: subset routing is not evaluated (all traffic to
`reviews-v1` is not visible to the rules), and the call graph cannot differ by version
(`reviews-v1` does not call `ratings`; v2 and v3 do).
