"""Istio defaults that apply when a field is not set.

Pinned to Istio 1.32. Each value was checked against the API definitions in the
istio/api repository, branch release-1.32 (commit 97748e4), on 2026-12-15:

- networking/v1alpha3/virtual_service.proto
  * HTTPRoute.timeout: "Timeout for HTTP requests, default is disabled."
  * HTTPRetry.attempts: "The maximum possible number of requests made will be 1 + attempts."
  * HTTPRetry.per_try_timeout: defaults to the route timeout, "which means no timeout".
  * HTTPRetry.retry_on: if not specified on a VirtualService retry policy,
    "connect-failure,refused-stream,unavailable,cancelled".
- mesh/v1alpha1/config.proto
  * MeshConfig.default_http_retry_policy: "The default number of retry attempts is set at 2
    for these errors: connect-failure,refused-stream,unavailable,cancelled,retriable-status-codes"
- networking/v1alpha3/destination_rule.proto
  * ConnectionPoolSettings.HTTPSettings.max_retries: "Defaults to 2^32-1" (no retry budget).

A cluster's MeshConfig can override the mesh-wide retry policy. OutageDNA cannot see it
offline, so findings based on these values carry lower confidence.
"""

from typing import Final

ISTIO_VERSION: Final = "1.32"
SOURCE: Final = "https://github.com/istio/api/tree/release-1.32"

# No route timeout unless one is set.
ROUTE_TIMEOUT: Final = None

# Mesh-wide retry policy used when a route sets no `retries` block.
MESH_DEFAULT_RETRY_ATTEMPTS: Final = 2
MESH_DEFAULT_RETRY_ON: Final = (
    "connect-failure,refused-stream,unavailable,cancelled,retriable-status-codes"
)

# retryOn used when a VirtualService sets `retries` but no `retryOn`.
VIRTUAL_SERVICE_DEFAULT_RETRY_ON: Final = "connect-failure,refused-stream,unavailable,cancelled"

# connectionPool.http.maxRetries when unset: effectively unlimited.
DEFAULT_MAX_RETRIES: Final = 2**32 - 1
