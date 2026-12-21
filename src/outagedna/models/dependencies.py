"""Schema for the supplementary dependencies.yaml file (outagedna.io/v1alpha1)."""

from datetime import timedelta
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from outagedna.ingest.durations import parse_duration

API_VERSION = "outagedna.io/v1alpha1"
KIND = "ServiceDependencies"

_NAME_PATTERN = r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$"


class _Strict(BaseModel):
    # Unknown keys are errors: typos in this file silently change the graph otherwise.
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class Criticality(StrEnum):
    HARD = "hard"
    SOFT = "soft"


class Fallback(StrEnum):
    NONE = "none"
    CACHED = "cached"
    DEGRADED = "degraded"
    STATIC = "static"


class AppRetries(_Strict):
    """Retries performed in application code, invisible to Istio."""

    attempts: int = Field(ge=0, le=100)


class Call(_Strict):
    target: str = Field(pattern=_NAME_PATTERN)
    criticality: Criticality = Criticality.HARD
    fallback: Fallback = Fallback.NONE
    app_retries: AppRetries | None = Field(default=None, alias="appRetries")
    # How long application code waits for one try of this call before giving up (for
    # example a client library timeout), as an Istio duration such as "3s". Invisible to
    # Istio. Each application retry gets its own appTimeout.
    app_timeout: timedelta | None = Field(default=None, alias="appTimeout")

    @field_validator("app_timeout", mode="before")
    @classmethod
    def _parse_app_timeout(cls, value: object) -> object:
        if value is None or isinstance(value, timedelta):
            return value
        parsed = parse_duration(value)
        if parsed <= timedelta(0):
            raise ValueError("appTimeout must be greater than 0")
        return parsed


class DeclaredService(_Strict):
    name: str = Field(pattern=_NAME_PATTERN)
    namespace: str | None = Field(default=None, pattern=_NAME_PATTERN)
    calls: list[Call] = Field(default_factory=list)

    @model_validator(mode="after")
    def _no_duplicate_targets(self) -> Self:
        seen: set[str] = set()
        for call in self.calls:
            if call.target in seen:
                raise ValueError(f"service '{self.name}' declares target '{call.target}' twice")
            seen.add(call.target)
        return self


class ExternalService(_Strict):
    name: str = Field(pattern=_NAME_PATTERN)
    host: str = Field(min_length=1)


class Metadata(_Strict):
    name: str = Field(min_length=1)


class DependencySpec(_Strict):
    default_namespace: str = Field(default="default", alias="defaultNamespace")
    entrypoints: list[str] = Field(min_length=1)
    services: list[DeclaredService] = Field(default_factory=list)
    externals: list[ExternalService] = Field(default_factory=list)

    @model_validator(mode="after")
    def _references_resolve(self) -> Self:
        internal = [s.name for s in self.services]
        external = [e.name for e in self.externals]
        duplicates = {n for n in internal + external if (internal + external).count(n) > 1}
        if duplicates:
            raise ValueError(f"names declared more than once: {sorted(duplicates)}")
        for svc in self.services:
            for call in svc.calls:
                if call.target == svc.name:
                    raise ValueError(f"service '{svc.name}' calls itself")
        for entry in self.entrypoints:
            if entry not in internal:
                raise ValueError(f"entrypoint '{entry}' is not a declared service")
        return self


class ServiceDependencies(_Strict):
    """The parsed file.

    A call target that is neither listed under services nor externals is an internal
    leaf service in the default namespace. Whether it exists is checked against the
    Kubernetes manifests, so a typo surfaces as a missing Service.
    """

    api_version: Literal["outagedna.io/v1alpha1"] = Field(alias="apiVersion")
    kind: Literal["ServiceDependencies"]
    metadata: Metadata
    spec: DependencySpec

    def internal_services(self) -> list[DeclaredService]:
        """Declared services plus implicit leaf services, in a stable order."""
        declared = {s.name: s for s in self.spec.services}
        externals = {e.name for e in self.spec.externals}
        result = list(self.spec.services)
        for svc in self.spec.services:
            for call in svc.calls:
                if call.target not in declared and call.target not in externals:
                    leaf = DeclaredService(name=call.target)
                    declared[leaf.name] = leaf
                    result.append(leaf)
        return result
