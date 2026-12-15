"""Parse Istio VirtualService and DestinationRule objects.

MVP scope: HTTP routes only. Route `match` conditions are recorded but not evaluated.
"""

from datetime import timedelta
from typing import Any

from outagedna.ingest import istio_defaults
from outagedna.ingest.common import ParseProblem, mapping, metadata, source_of
from outagedna.ingest.durations import parse_duration
from outagedna.ingest.yaml_loader import LineDict, RawDocument
from outagedna.models.inventory import (
    DestinationRuleDef,
    HttpRoute,
    Origin,
    RetryPolicy,
    VirtualServiceDef,
)


def _duration(node: LineDict, key: str, where: str) -> timedelta | None:
    value = node.get(key)
    if value is None:
        return None
    try:
        return parse_duration(value)
    except ValueError as exc:
        raise ParseProblem(f"{where}.{key}: {exc}", node.line_of(key)) from exc


def _str_list(value: Any, where: str, line: int) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ParseProblem(f"{where} must be a list of strings", line)
    return list(value)


def _retries(doc: RawDocument, route: LineDict, where: str) -> RetryPolicy | None:
    if "retries" not in route:
        return None
    node = mapping(route.get("retries"), where=f"{where}.retries", line=route.line_of("retries"))
    attempts = node.get("attempts", 0)
    if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0:
        raise ParseProblem(f"{where}.retries.attempts must be >= 0", node.line_of("attempts"))
    retry_on = node.get("retryOn")
    return RetryPolicy(
        attempts=attempts,
        per_try_timeout=_duration(node, "perTryTimeout", f"{where}.retries"),
        retry_on=str(retry_on) if retry_on else istio_defaults.VIRTUAL_SERVICE_DEFAULT_RETRY_ON,
        retry_on_origin=Origin.EXPLICIT if retry_on else Origin.PLATFORM_DEFAULT,
        source=source_of(doc, node, "attempts"),
    )


def parse_virtual_service(doc: RawDocument, default_namespace: str) -> VirtualServiceDef:
    name, namespace = metadata(doc, default_namespace)
    spec = mapping(doc.data.get("spec"), where="spec", line=doc.line)
    hosts = _str_list(spec.get("hosts"), "spec.hosts", spec.line_of("hosts"))
    if not hosts:
        raise ParseProblem("spec.hosts is empty", spec.line)
    gateways = _str_list(spec.get("gateways"), "spec.gateways", spec.line_of("gateways"))
    raw_http = spec.get("http") or []
    if not isinstance(raw_http, list):
        raise ParseProblem("spec.http must be a list", spec.line_of("http"))
    routes: list[HttpRoute] = []
    for i, raw in enumerate(raw_http):
        where = f"spec.http[{i}]"
        route = mapping(raw, where=where, line=spec.line_of("http"))
        destinations: list[str] = []
        for d in route.get("route") or []:
            dest = mapping(mapping(d, where=f"{where}.route").get("destination"), where=where)
            if isinstance(dest.get("host"), str):
                destinations.append(dest["host"])
        routes.append(
            HttpRoute(
                index=i,
                has_match=bool(route.get("match")),
                destination_hosts=destinations,
                timeout=_duration(route, "timeout", where),
                retries=_retries(doc, route, where),
                source=source_of(doc, route),
            )
        )
    return VirtualServiceDef(
        name=name,
        namespace=namespace,
        hosts=hosts,
        gateways=gateways,
        http=routes,
        source=source_of(doc),
    )


def parse_destination_rule(doc: RawDocument, default_namespace: str) -> DestinationRuleDef:
    name, namespace = metadata(doc, default_namespace)
    spec = mapping(doc.data.get("spec"), where="spec", line=doc.line)
    host = spec.get("host")
    if not isinstance(host, str) or not host:
        raise ParseProblem("spec.host is missing", spec.line)
    policy = mapping(spec.get("trafficPolicy"), where="spec.trafficPolicy")
    pool = mapping(policy.get("connectionPool"), where="spec.trafficPolicy.connectionPool")
    http = mapping(pool.get("http"), where="spec.trafficPolicy.connectionPool.http")
    max_retries = http.get("maxRetries")
    if max_retries is not None and (
        isinstance(max_retries, bool) or not isinstance(max_retries, int)
    ):
        raise ParseProblem(
            "connectionPool.http.maxRetries must be an integer", http.line_of("maxRetries")
        )
    return DestinationRuleDef(
        name=name,
        namespace=namespace,
        host=host,
        has_connection_pool=bool(pool),
        max_retries=max_retries,
        has_outlier_detection="outlierDetection" in policy,
        has_subsets_or_port_settings=bool(spec.get("subsets"))
        or bool(policy.get("portLevelSettings")),
        source=source_of(doc),
    )
