"""Parse the Kubernetes kinds OutageDNA uses into inventory models."""

from typing import Any

from outagedna.ingest.common import ParseProblem, mapping, metadata, source_of, str_map
from outagedna.ingest.yaml_loader import RawDocument
from outagedna.models.inventory import (
    Autoscaler,
    DisruptionBudget,
    Origin,
    ServiceDef,
    Workload,
)

# Kubernetes default for spec.replicas and HPA spec.minReplicas.
K8S_DEFAULT_REPLICAS = 1


def _int_field(node: Any, key: str, where: str) -> int | None:
    value = node.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ParseProblem(f"{where}.{key} must be a non-negative integer", node.line_of(key))
    return value


def parse_workload(doc: RawDocument, default_namespace: str) -> Workload:
    name, namespace = metadata(doc, default_namespace)
    spec = mapping(doc.data.get("spec"), where="spec", line=doc.line)
    replicas = _int_field(spec, "replicas", "spec")
    template = mapping(spec.get("template"), where="spec.template", line=spec.line)
    tmeta = mapping(template.get("metadata"), where="spec.template.metadata", line=template.line)
    pod_labels = str_map(tmeta.get("labels"), where="spec.template.metadata.labels")
    pod_spec = mapping(template.get("spec"), where="spec.template.spec", line=template.line)
    affinity = mapping(pod_spec.get("affinity"), where="spec.template.spec.affinity")
    has_spread = bool(pod_spec.get("topologySpreadConstraints")) or bool(
        affinity.get("podAntiAffinity")
    )
    return Workload(
        kind=str(doc.data["kind"]),
        name=name,
        namespace=namespace,
        replicas=K8S_DEFAULT_REPLICAS if replicas is None else replicas,
        replicas_origin=Origin.PLATFORM_DEFAULT if replicas is None else Origin.EXPLICIT,
        pod_labels=pod_labels,
        has_spread=has_spread,
        source=source_of(doc, spec, "replicas") if replicas is not None else source_of(doc),
    )


def parse_service(doc: RawDocument, default_namespace: str) -> ServiceDef:
    name, namespace = metadata(doc, default_namespace)
    spec = mapping(doc.data.get("spec"), where="spec", line=doc.line)
    return ServiceDef(
        name=name,
        namespace=namespace,
        selector=str_map(spec.get("selector"), where="spec.selector"),
        source=source_of(doc),
    )


def parse_autoscaler(doc: RawDocument, default_namespace: str) -> Autoscaler:
    name, namespace = metadata(doc, default_namespace)
    spec = mapping(doc.data.get("spec"), where="spec", line=doc.line)
    target = mapping(spec.get("scaleTargetRef"), where="spec.scaleTargetRef", line=spec.line)
    if not target.get("kind") or not target.get("name"):
        raise ParseProblem("spec.scaleTargetRef needs kind and name", target.line or spec.line)
    min_replicas = _int_field(spec, "minReplicas", "spec")
    return Autoscaler(
        name=name,
        namespace=namespace,
        target_kind=str(target["kind"]),
        target_name=str(target["name"]),
        min_replicas=K8S_DEFAULT_REPLICAS if min_replicas is None else min_replicas,
        min_replicas_origin=Origin.PLATFORM_DEFAULT if min_replicas is None else Origin.EXPLICIT,
        source=source_of(doc, spec, "minReplicas"),
    )


def parse_disruption_budget(doc: RawDocument, default_namespace: str) -> DisruptionBudget:
    name, namespace = metadata(doc, default_namespace)
    spec = mapping(doc.data.get("spec"), where="spec", line=doc.line)
    selector = mapping(spec.get("selector"), where="spec.selector", line=spec.line)
    if selector.get("matchExpressions"):
        raise ParseProblem(
            "spec.selector.matchExpressions is not supported yet; use matchLabels",
            selector.line_of("matchExpressions"),
        )
    return DisruptionBudget(
        name=name,
        namespace=namespace,
        match_labels=str_map(selector.get("matchLabels"), where="spec.selector.matchLabels"),
        source=source_of(doc),
    )
