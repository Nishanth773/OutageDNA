import pytest

from outagedna.ingest.common import ParseProblem
from outagedna.ingest.kubernetes import (
    parse_autoscaler,
    parse_disruption_budget,
    parse_service,
    parse_workload,
)
from outagedna.ingest.yaml_loader import load_file
from outagedna.models.inventory import Origin

DEPLOYMENT = """\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: inventory
spec:
  replicas: 1
  template:
    metadata:
      labels: {app: inventory}
    spec:
      containers: []
"""


def _doc(write, text: str):
    return load_file(write("x.yaml", text))[0]


def test_deployment_replicas_and_line(write) -> None:
    w = parse_workload(_doc(write, DEPLOYMENT), "shop")
    assert (w.name, w.namespace, w.replicas) == ("inventory", "shop", 1)
    assert w.replicas_origin == Origin.EXPLICIT
    assert w.source.line == 6
    assert w.pod_labels == {"app": "inventory"}
    assert not w.has_spread


def test_missing_replicas_uses_kubernetes_default(write) -> None:
    w = parse_workload(_doc(write, DEPLOYMENT.replace("  replicas: 1\n", "")), "shop")
    assert w.replicas == 1
    assert w.replicas_origin == Origin.PLATFORM_DEFAULT


@pytest.mark.parametrize(
    "extra",
    [
        "      topologySpreadConstraints:\n        - maxSkew: 1\n",
        "      affinity:\n        podAntiAffinity:\n"
        "          requiredDuringSchedulingIgnoredDuringExecution: []\n",
    ],
)
def test_spread_detection(write, extra: str) -> None:
    text = DEPLOYMENT.replace("      containers: []\n", "      containers: []\n" + extra)
    assert parse_workload(_doc(write, text), "shop").has_spread


def test_negative_replicas_is_a_parse_problem(write) -> None:
    with pytest.raises(ParseProblem, match="replicas"):
        parse_workload(_doc(write, DEPLOYMENT.replace("replicas: 1", "replicas: -1")), "shop")


def test_service_selector(write) -> None:
    text = (
        "apiVersion: v1\nkind: Service\nmetadata:\n  name: a\n  namespace: ns\n"
        "spec:\n  selector: {app: a}\n"
    )
    s = parse_service(_doc(write, text), "shop")
    assert (s.namespace, s.selector) == ("ns", {"app": "a"})


def test_hpa_min_replicas_default(write) -> None:
    text = (
        "apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: a\n"
        "spec:\n  scaleTargetRef: {kind: Deployment, name: a}\n  maxReplicas: 5\n"
    )
    a = parse_autoscaler(_doc(write, text), "shop")
    assert (a.target_name, a.min_replicas, a.min_replicas_origin) == (
        "a",
        1,
        Origin.PLATFORM_DEFAULT,
    )


def test_pdb_match_expressions_not_supported(write) -> None:
    text = (
        "apiVersion: policy/v1\nkind: PodDisruptionBudget\nmetadata:\n  name: a\n"
        "spec:\n  selector:\n    matchExpressions: [{key: app, operator: In, values: [a]}]\n"
    )
    with pytest.raises(ParseProblem, match="matchExpressions"):
        parse_disruption_budget(_doc(write, text), "shop")
