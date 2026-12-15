# shop-risky

A five-service shop built to trigger each OutageDNA rule at least once:

- `inventory` runs a single replica and is a hard dependency of `checkout` and `catalog`.
- Retries are stacked on frontend -> checkout -> payment -> card-processor, without route timeouts.
- `payment` has no outlier detection and no retry budget.

Validate it with:

```bash
outagedna validate -m examples/shop-risky/k8s -m examples/shop-risky/istio \
  -d examples/shop-risky/dependencies.yaml
```
