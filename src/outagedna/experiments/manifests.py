"""Kubernetes manifests for sandbox experiments. Pure functions: no cluster access."""

import json
from importlib import resources
from typing import Any

import yaml

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.graph import NodeKind
from outagedna.models.inventory import Inventory, Workload

SCRIPT_IMAGE = "python:3.12-alpine"
SCRIPTS_CONFIGMAP = "outagedna-scripts"
SCRIPT_NAMES = ("relay.py", "fault_server.py", "load.py")
LOAD_JOB = "outagedna-load"
FAULT_LABEL = "outagedna.io/fault"
MANAGED = {"app.kubernetes.io/managed-by": "outagedna"}

Manifest = dict[str, Any]


def script_source(name: str) -> str:
    return (resources.files("outagedna.experiments.scripts") / name).read_text(encoding="utf-8")


def fault_deployment_name(workload: Workload) -> str:
    return f"outagedna-fault-{workload.name}"


def service_url(service_id: str, port: int) -> str:
    namespace, name = service_id.split("/", 1)
    return f"http://{name}.{namespace}.svc.cluster.local:{port}/"


def find_workload(inventory: Inventory, service_id: str) -> Workload | None:
    """The Deployment or StatefulSet whose pods the Kubernetes Service selects."""
    if "/" not in service_id:
        return None
    namespace, name = service_id.split("/", 1)
    svc = next((s for s in inventory.services if s.namespace == namespace and s.name == name), None)
    if svc is None or not svc.selector:
        return None
    return next(
        (
            w
            for w in inventory.workloads
            if w.namespace == namespace and svc.selector.items() <= w.pod_labels.items()
        ),
        None,
    )


def scripts_configmap(namespace: str) -> Manifest:
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": SCRIPTS_CONFIGMAP, "namespace": namespace, "labels": MANAGED},
        "data": {name: script_source(name) for name in SCRIPT_NAMES},
    }


def _python_container(name: str, script: str, port: int, env: dict[str, str]) -> Manifest:
    return {
        "name": name,
        "image": SCRIPT_IMAGE,
        "command": ["python", "-u", f"/scripts/{script}"],
        "env": [{"name": k, "value": v} for k, v in {"PORT": str(port), **env}.items()],
        "ports": [{"containerPort": port}],
        "volumeMounts": [{"name": "scripts", "mountPath": "/scripts"}],
    }


def _scripts_volume() -> Manifest:
    return {"name": "scripts", "configMap": {"name": SCRIPTS_CONFIGMAP}}


def demo_manifests(inventory: Inventory, graph: ServiceGraph, port: int) -> list[Manifest]:
    """Relay Deployments that stand in for every internal service's real image.

    Each keeps the original Deployment's name, namespace, replicas and pod labels, so the
    example's Services, VirtualServices and DestinationRules apply unchanged. Calls to
    external services are left out: the demo treats them as always succeeding.
    """
    out: list[Manifest] = []
    namespaces = sorted({n.namespace for n in graph.nodes() if n.namespace})
    out += [scripts_configmap(ns) for ns in namespaces]
    for node in graph.nodes():
        if node.kind != NodeKind.INTERNAL:
            continue
        workload = find_workload(inventory, node.id)
        if workload is None:
            continue
        calls = []
        for target in graph.callees(node.id):
            edge = graph.edge(node.id, target)
            if graph.node(target).kind != NodeKind.INTERNAL:
                continue
            calls.append(
                {
                    "url": service_url(target, port),
                    "hard": edge.criticality.value == "hard",
                    "app_retries": edge.app_retry_attempts,
                    "app_timeout_s": (
                        edge.app_timeout.total_seconds() if edge.app_timeout is not None else None
                    ),
                }
            )
        out.append(
            {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": workload.name,
                    "namespace": workload.namespace,
                    "labels": MANAGED,
                },
                "spec": {
                    "replicas": workload.replicas,
                    "selector": {"matchLabels": dict(workload.pod_labels)},
                    "template": {
                        "metadata": {"labels": dict(workload.pod_labels)},
                        "spec": {
                            "containers": [
                                _python_container(
                                    workload.name,
                                    "relay.py",
                                    port,
                                    {"CALLS": _json(calls)},
                                )
                            ],
                            "volumes": [_scripts_volume()],
                        },
                    },
                },
            }
        )
    return out


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def fault_deployment(workload: Workload, port: int, status: int) -> Manifest:
    """One fault-server pod that the target's Service selects in place of the real pods.

    Its own selector uses a label the original Deployment does not have, so the two
    Deployments never manage each other's pods.
    """
    name = fault_deployment_name(workload)
    labels = {**workload.pod_labels, FAULT_LABEL: workload.name}
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name, "namespace": workload.namespace, "labels": MANAGED},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {FAULT_LABEL: workload.name}},
            "template": {
                "metadata": {"labels": labels},
                "spec": {
                    "containers": [
                        _python_container(
                            "fault", "fault_server.py", port, {"FAULT_STATUS": str(status)}
                        )
                    ],
                    "volumes": [_scripts_volume()],
                },
            },
        },
    }


def load_job(namespace: str, url: str, requests: int) -> Manifest:
    """A Job without a sidecar that sends `requests` sequential requests to the entrypoint."""
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": LOAD_JOB, "namespace": namespace, "labels": MANAGED},
        "spec": {
            "backoffLimit": 0,
            "template": {
                "metadata": {"annotations": {"sidecar.istio.io/inject": "false"}},
                "spec": {
                    "restartPolicy": "Never",
                    "containers": [
                        {
                            **_python_container(
                                "load",
                                "load.py",
                                8080,
                                {"ENTRY_URL": url, "REQUESTS": str(requests)},
                            ),
                            "ports": [],
                        }
                    ],
                    "volumes": [_scripts_volume()],
                },
            },
        },
    }


def to_yaml(manifests: list[Manifest]) -> str:
    return yaml.safe_dump_all(manifests, sort_keys=False)
