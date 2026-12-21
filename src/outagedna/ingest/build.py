"""Turn manifest files and a dependency file into one validated Inventory."""

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from outagedna.ingest import istio, kubernetes
from outagedna.ingest.common import ParseProblem, notice, source_of
from outagedna.ingest.dependencies import load_dependencies
from outagedna.ingest.hosts import HostResolver, external_id, internal_id
from outagedna.ingest.yaml_loader import RawDocument, load_paths
from outagedna.models.dependencies import ServiceDependencies
from outagedna.models.inventory import Inventory, ServiceDef, Workload
from outagedna.models.source import Notice, NoticeLevel

ISTIO_NETWORKING = "networking.istio.io"

Parser = Callable[[RawDocument, str], Any]

# (api group, kind) -> (inventory field, parser)
_PARSERS: dict[tuple[str, str], tuple[str, Parser]] = {
    ("apps", "Deployment"): ("workloads", kubernetes.parse_workload),
    ("apps", "StatefulSet"): ("workloads", kubernetes.parse_workload),
    ("", "Service"): ("services", kubernetes.parse_service),
    ("autoscaling", "HorizontalPodAutoscaler"): ("autoscalers", kubernetes.parse_autoscaler),
    ("policy", "PodDisruptionBudget"): ("disruption_budgets", kubernetes.parse_disruption_budget),
    (ISTIO_NETWORKING, "VirtualService"): ("virtual_services", istio.parse_virtual_service),
    (ISTIO_NETWORKING, "DestinationRule"): ("destination_rules", istio.parse_destination_rule),
}


def _group(api_version: str) -> str:
    return api_version.split("/", 1)[0] if "/" in api_version else ""


def _selects(service: ServiceDef, workload: Workload) -> bool:
    return (
        bool(service.selector)
        and service.namespace == workload.namespace
        and all(workload.pod_labels.get(k) == v for k, v in service.selector.items())
    )


def build_inventory(
    manifest_paths: Iterable[Path],
    dependencies_path: Path,
    base: Path | None = None,
) -> Inventory:
    deps_shown = (
        dependencies_path.relative_to(base).as_posix()
        if base and dependencies_path.is_relative_to(base)
        else dependencies_path.as_posix()
    )
    deps = load_dependencies(dependencies_path, deps_shown)
    default_ns = deps.spec.default_namespace
    docs = load_paths(manifest_paths, base)

    collected: dict[str, list[Any]] = {field: [] for field, _ in _PARSERS.values()}
    notices: list[Notice] = []
    for doc in docs:
        api_version = str(doc.data.get("apiVersion", ""))
        kind = str(doc.data.get("kind", ""))
        entry = _PARSERS.get((_group(api_version), kind))
        if entry is None:
            notices.append(
                notice(
                    NoticeLevel.INFO,
                    "INGEST-SKIPPED",
                    f"{kind or 'unknown kind'} ignored",
                    source_of(doc),
                )
            )
            continue
        field, parser = entry
        try:
            collected[field].append(parser(doc, default_ns))
        except ParseProblem as exc:
            src = source_of(doc)
            if exc.line is not None:
                src = src.model_copy(update={"line": exc.line})
            notices.append(notice(NoticeLevel.WARNING, "INGEST-PARSE", str(exc), src))

    notices.extend(_cross_check(deps, collected))
    return Inventory(
        **collected,
        dependencies=deps,
        dependencies_source=deps_shown,
        notices=notices,
    )


def _cross_check(deps: ServiceDependencies, c: dict[str, list[Any]]) -> list[Notice]:
    out: list[Notice] = []
    default_ns = deps.spec.default_namespace
    services: list[ServiceDef] = c["services"]
    workloads: list[Workload] = c["workloads"]
    service_ids = {internal_id(s.namespace, s.name): s for s in services}

    for declared in deps.internal_services():
        sid = internal_id(declared.namespace or default_ns, declared.name)
        svc = service_ids.get(sid)
        if svc is None:
            out.append(
                notice(
                    NoticeLevel.ERROR,
                    "DEP-NO-SERVICE",
                    f"service {sid} from the dependency file has no Kubernetes Service "
                    "in the manifests (check for a typo)",
                    None,
                )
            )
            continue
        matches = [w for w in workloads if _selects(svc, w)]
        if not matches:
            out.append(
                notice(
                    NoticeLevel.WARNING,
                    "DEP-NO-WORKLOAD",
                    f"Service {sid} selects no Deployment or StatefulSet; replica count unknown",
                    svc.source,
                )
            )
        elif len(matches) > 1:
            out.append(
                notice(
                    NoticeLevel.WARNING,
                    "DEP-MANY-WORKLOADS",
                    f"Service {sid} selects {len(matches)} workloads",
                    svc.source,
                )
            )

    resolver = HostResolver(
        internal=frozenset(service_ids),
        externals={e.host.lower(): external_id(e.name) for e in deps.spec.externals},
    )
    seen_hosts: dict[str, str] = {}
    for vs in c["virtual_services"]:
        for host in vs.hosts:
            resolved = resolver.resolve(host, vs.namespace)
            if resolved is None:
                out.append(
                    notice(
                        NoticeLevel.INFO,
                        "ISTIO-UNKNOWN-HOST",
                        f"VirtualService {vs.namespace}/{vs.name} host '{host}' "
                        "matches no declared service; ignored",
                        vs.source,
                    )
                )
            elif vs.applies_to_mesh:
                if resolved in seen_hosts:
                    out.append(
                        notice(
                            NoticeLevel.WARNING,
                            "ISTIO-MULTI-VS",
                            f"{resolved} has more than one mesh VirtualService "
                            f"({seen_hosts[resolved]}, {vs.namespace}/{vs.name}); "
                            "merging is not supported, the first is used",
                            vs.source,
                        )
                    )
                else:
                    seen_hosts[resolved] = f"{vs.namespace}/{vs.name}"
        for route in vs.http:
            if route.has_match:
                out.append(
                    notice(
                        NoticeLevel.INFO,
                        "ISTIO-MATCH-NOT-EVALUATED",
                        f"VirtualService {vs.namespace}/{vs.name} route {route.index} "
                        "has match conditions, which are not evaluated",
                        route.source,
                    )
                )
    for dr in c["destination_rules"]:
        if resolver.resolve(dr.host, dr.namespace) is None:
            out.append(
                notice(
                    NoticeLevel.INFO,
                    "ISTIO-UNKNOWN-HOST",
                    f"DestinationRule {dr.namespace}/{dr.name} host '{dr.host}' "
                    "matches no declared service; ignored",
                    dr.source,
                )
            )
        if dr.has_subsets_or_port_settings:
            out.append(
                notice(
                    NoticeLevel.INFO,
                    "ISTIO-SUBSETS-NOT-EVALUATED",
                    f"DestinationRule {dr.namespace}/{dr.name} has subsets or port-level "
                    "settings; only the top-level traffic policy is used",
                    dr.source,
                )
            )
    return out
