"""Typed node and edge data stored in the ServiceGraph."""

from datetime import timedelta
from enum import StrEnum

from pydantic import Field

from outagedna.models.base import FrozenModel
from outagedna.models.dependencies import Criticality, Fallback
from outagedna.models.inventory import Origin
from outagedna.models.source import SourceRef


class NodeKind(StrEnum):
    INTERNAL = "internal"
    EXTERNAL = "external"


class ServiceNode(FrozenModel):
    id: str  # "namespace/name" or "ext/name"
    name: str
    namespace: str | None
    kind: NodeKind
    is_entrypoint: bool = False
    replicas: int | None = None  # None: no workload found (or external)
    replicas_origin: Origin = Origin.UNKNOWN
    hpa_min_replicas: int | None = None
    has_pdb: bool | None = None  # None: unknown (external or no workload)
    has_spread: bool | None = None
    # Workloads the Kubernetes Service selects, as "Kind/name". Replica facts are set only
    # when there is exactly one; with none or several they stay unknown (see ODNA-X002).
    workloads: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)

    @property
    def effective_min_replicas(self) -> int | None:
        """HPA minReplicas if an HPA targets the workload, else spec.replicas."""
        if self.hpa_min_replicas is not None:
            return self.hpa_min_replicas
        return self.replicas


class EdgeRetry(FrozenModel):
    """Mesh retry policy the caller's sidecar applies to this call."""

    attempts: int = Field(ge=0)
    per_try_timeout: timedelta | None
    retry_on: str
    origin: Origin  # EXPLICIT from a VirtualService, PLATFORM_DEFAULT from Istio defaults
    source: SourceRef | None = None


class CallEdge(FrozenModel):
    source: str
    target: str
    criticality: Criticality
    fallback: Fallback
    app_retry_attempts: int = Field(default=0, ge=0)
    app_timeout: timedelta | None = None  # per application try, from dependencies.yaml
    mesh_retries: EdgeRetry
    timeout: timedelta | None
    timeout_origin: Origin
    has_outlier_detection: bool
    max_retries: int  # connectionPool.http.maxRetries (Istio default: 2^32-1)
    max_retries_origin: Origin
    policy_origin: Origin  # UNKNOWN when route match conditions make the policy uncertain
    virtual_service: SourceRef | None = None
    destination_rule: SourceRef | None = None
    notes: list[str] = Field(default_factory=list)

    @property
    def tries(self) -> int:
        """Worst-case requests to the target per request from the source."""
        return (1 + self.mesh_retries.attempts) * (1 + self.app_retry_attempts)

    @property
    def worst_case_latency(self) -> timedelta | None:
        """Longest a single call can take, or None if unbounded.

        One application try is bounded by the route timeout, by perTryTimeout across all
        mesh tries, and by appTimeout, whichever is shortest. Application retries repeat it.
        """
        per_app_try = self.app_try_limit
        if per_app_try is None:
            return None
        return per_app_try * (1 + self.app_retry_attempts)

    @property
    def app_try_limit(self) -> timedelta | None:
        """Longest one application try (all of its mesh tries) can take, or None."""
        limits = [t for t in (self.timeout, self.app_timeout) if t is not None]
        per_try = self.mesh_retries.per_try_timeout
        if per_try is not None:
            limits.append(per_try * (1 + self.mesh_retries.attempts))
        return min(limits, default=None)
