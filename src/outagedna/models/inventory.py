"""Normalised view of the Kubernetes and Istio objects OutageDNA understands.

Only the fields the rules need are kept. Every object records its SourceRef.
"""

from datetime import timedelta
from enum import StrEnum

from pydantic import Field

from outagedna.models.base import FrozenModel
from outagedna.models.dependencies import ServiceDependencies
from outagedna.models.source import Notice, SourceRef


class Origin(StrEnum):
    """Where an effective value came from. Drives finding confidence."""

    EXPLICIT = "explicit"
    PLATFORM_DEFAULT = "platform_default"  # Kubernetes or Istio documented default
    UNKNOWN = "unknown"


class Workload(FrozenModel):
    kind: str  # Deployment | StatefulSet
    name: str
    namespace: str
    replicas: int
    replicas_origin: Origin
    pod_labels: dict[str, str]
    has_spread: bool  # topologySpreadConstraints or podAntiAffinity
    source: SourceRef


class ServiceDef(FrozenModel):
    name: str
    namespace: str
    selector: dict[str, str]
    source: SourceRef


class Autoscaler(FrozenModel):
    name: str
    namespace: str
    target_kind: str
    target_name: str
    min_replicas: int
    min_replicas_origin: Origin
    source: SourceRef


class DisruptionBudget(FrozenModel):
    name: str
    namespace: str
    match_labels: dict[str, str]
    source: SourceRef


class RetryPolicy(FrozenModel):
    attempts: int = Field(ge=0)
    per_try_timeout: timedelta | None = None
    retry_on: str
    retry_on_origin: Origin
    source: SourceRef

    @property
    def total_tries(self) -> int:
        """Maximum requests per call: the first try plus retries."""
        return 1 + self.attempts


class HttpRoute(FrozenModel):
    index: int
    has_match: bool  # match conditions are not evaluated in the MVP
    destination_hosts: list[str]
    timeout: timedelta | None
    retries: RetryPolicy | None  # None means not set on the route (Istio default applies)
    source: SourceRef


class VirtualServiceDef(FrozenModel):
    name: str
    namespace: str
    hosts: list[str]
    gateways: list[str]
    http: list[HttpRoute]
    source: SourceRef

    @property
    def applies_to_mesh(self) -> bool:
        """True when sidecars (not only gateways) use this VirtualService."""
        return not self.gateways or "mesh" in self.gateways


class DestinationRuleDef(FrozenModel):
    name: str
    namespace: str
    host: str
    has_connection_pool: bool
    max_retries: int | None  # connectionPool.http.maxRetries
    has_outlier_detection: bool
    has_subsets_or_port_settings: bool
    source: SourceRef


class Inventory(FrozenModel):
    workloads: list[Workload] = Field(default_factory=list)
    services: list[ServiceDef] = Field(default_factory=list)
    autoscalers: list[Autoscaler] = Field(default_factory=list)
    disruption_budgets: list[DisruptionBudget] = Field(default_factory=list)
    virtual_services: list[VirtualServiceDef] = Field(default_factory=list)
    destination_rules: list[DestinationRuleDef] = Field(default_factory=list)
    dependencies: ServiceDependencies
    dependencies_source: str
    notices: list[Notice] = Field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(n.level == "error" for n in self.notices)
