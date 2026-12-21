# Sandbox experiments

`outagedna experiment` checks a predicted retry storm by making a service fail in a
**disposable local cluster** and counting the requests that reach it. Results have
evidence level **measured**. They show what happened in that sandbox, with that
configuration. Production traffic, versions and settings can differ.

> Never run experiments against production. The tool refuses to, but the rule comes first.

## Safety gate

`experiment run` checks these before it changes anything. There is no flag to skip them.

1. `--context` must be given explicitly and must start with `kind-`, `k3d-`, `minikube` or
   `docker-desktop`. It is checked before any `kubectl` call.
2. The target namespace must not be `default`, `kube-system`, `kube-public`,
   `kube-node-lease` or `istio-system`.
3. The namespace must carry the label `outagedna.io/sandbox=true`. This is the only
   cluster read made before the gate passes.

Every `kubectl` call names `--context` and `--namespace` explicitly, so the current
kubeconfig context is never used by accident.

## What a run does

```text
1. apply ConfigMap outagedna-scripts and Deployment outagedna-fault-<name>
   (a fault server whose pods carry the target's labels, so its Service selects it)
2. scale the target Deployment to 0 and wait for its pods to stop
3. run Job outagedna-load (no sidecar): N sequential requests to the entrypoint
4. count the requests the fault server logged
5. always, in a finally block: scale the target back to its previous replicas,
   delete the fault Deployment and the Job
```

`outagedna experiment plan` prints the same steps and the manifests without contacting any
cluster. The result JSON records whether rollback succeeded (`rolled_back`).

### Why a fault server instead of Istio fault injection

Istio's API documentation for `HTTPRoute.fault` says: "Note that timeouts or retries will
not be enabled when faults are enabled on the client side." An injected abort would
therefore never be retried, and the experiment could not measure retry amplification.
Replacing the target's pods with a server that answers with an error lets every sidecar
apply its real retry policy. (Source: `networking/v1alpha3/virtual_service.proto` in
`istio/api`, branch `release-1.32`.)

## Runbook with kind and the demo app

The examples use placeholder images, so `experiment demo-manifests` generates a stand-in
for every internal service: a small Python relay (`python:3.12-alpine`, standard library
only) that makes the calls listed in `dependencies.yaml`, applies `appRetries` and `appTimeout` in
application code and answers 503 when a hard call fails. Mesh retries and timeouts come
from the Istio sidecars and the example's own VirtualServices. Calls to external services
are skipped (treated as successful).

```bash
# 1. A throwaway cluster with Istio (istiod only)
kind create cluster --name outagedna
istioctl install --set profile=minimal -y --context kind-outagedna

# 2. A sandbox namespace with sidecar injection
kubectl --context kind-outagedna create namespace shop
kubectl --context kind-outagedna label namespace shop \
  istio-injection=enabled outagedna.io/sandbox=true

# 3. The example's Services and Istio config, then the demo Deployments over its own
kubectl --context kind-outagedna apply -f examples/shop-risky/k8s -f examples/shop-risky/istio
outagedna experiment demo-manifests -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml | kubectl --context kind-outagedna apply -f -
kubectl --context kind-outagedna -n shop wait --for=condition=available deploy --all --timeout=300s

# 4. Preview, then run
outagedna experiment plan -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml --fail shop/inventory
outagedna experiment run  -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml --fail shop/inventory \
  --context kind-outagedna --requests 20 --out inventory-result.json

# 5. Add the measured result to the report
outagedna analyze -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml --simulate --experiment-results inventory-result.json

# 6. Clean up
kind delete cluster --name outagedna
```

To run against your own application in a sandbox, skip the demo step and deploy your own
images. The target must be a Deployment behind a Kubernetes Service.

## Reading the result

`ODNA-EXP001` reports the requests that reached the failed service per user request, next
to the simulation's estimate. Severity uses the R001 thresholds on measured requests
divided by the model's healthy baseline, and is `info` below them. Confidence is `medium`
because the sandbox is not production.

The simulation counts a mesh retry only when the route's `retryOn` covers the fault status
(by default 503), and passes `--status` to the model. A measured number that still differs
from the estimate can come from a MeshConfig that changes Istio's default retry policy,
from services that answer a different status than the one they received, or from
application code that does not match `appRetries`. See "Checked against a sandbox" in
[simulation.md](simulation.md) for a run where the two agreed.

## Limitations

- Only the `error` failure mode (fast HTTP error) is measured. `hang` is simulated only.
- Only Deployments can be failed; StatefulSets and external services cannot.
- Requests are sequential, so the run measures amplification, not behaviour under
  concurrency or overload.
- The context-name check cannot tell a renamed production context from a local one. The
  namespace label is the second, independent gate; do not add it outside a sandbox.
- These experiments have not been run as part of this repository's CI. Results exist only
  when you run them; OutageDNA never ships or invents measured numbers.
