"""Resolve Kubernetes and Istio host names to OutageDNA service ids.

Internal ids are "namespace/name"; external ids are "ext/name".
"""

from dataclasses import dataclass

CLUSTER_DOMAIN = "cluster.local"


def internal_id(namespace: str, name: str) -> str:
    return f"{namespace}/{name}"


def external_id(name: str) -> str:
    return f"ext/{name}"


def _is_service_fqdn(parts: list[str]) -> bool:
    """name.ns, name.ns.svc or name.ns.svc.cluster.local."""
    if len(parts) == 2:
        return True
    if len(parts) >= 3 and parts[2] == "svc":
        return len(parts) == 3 or ".".join(parts[3:]) == CLUSTER_DOMAIN
    return False


@dataclass(frozen=True)
class HostResolver:
    """Map a host string, seen from a namespace, to a known service id."""

    internal: frozenset[str]  # ids of known internal services
    externals: dict[str, str]  # host -> external id

    def resolve(self, host: str, from_namespace: str) -> str | None:
        """Return the service id for host, or None if it is unknown or a wildcard."""
        host = host.strip().lower()
        if not host or "*" in host:
            return None
        if host in self.externals:
            return self.externals[host]
        parts = host.split(".")
        candidate: str | None = None
        if len(parts) == 1:
            candidate = internal_id(from_namespace, parts[0])
        elif _is_service_fqdn(parts):
            candidate = internal_id(parts[1], parts[0])
        if candidate is not None and candidate in self.internal:
            return candidate
        return None
