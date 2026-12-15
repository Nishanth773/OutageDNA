# shop-hardened

The same shop as `shop-risky`, with mitigations applied:

- Every service runs 3 replicas with a PodDisruptionBudget and pod anti-affinity.
- Route timeouts on every hop, shrinking with depth (8s, 6s, 3s, 2s).
- Retries only on the edges closest to the failure (inventory, card-processor), each with
  a per-try timeout; all other routes set `attempts: 0` to turn off the mesh default.
- Every DestinationRule has outlier detection and a retry budget (`maxRetries`).
- `catalog -> inventory` is soft with a cached fallback; the external card processor has a
  degraded fallback.

OutageDNA should report no findings at medium severity or above for this app.
