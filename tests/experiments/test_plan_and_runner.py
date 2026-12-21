import json
from pathlib import Path

import pytest

from outagedna.experiments import manifests as m
from outagedna.experiments.kube import Kubectl, KubectlError
from outagedna.experiments.plan import build_plan
from outagedna.experiments.runner import ExperimentPlan, run_experiment
from outagedna.experiments.safety import SANDBOX_LABEL, SafetyError
from outagedna.experiments.scripts.fault_server import MARKER
from outagedna.graph.builder import build_graph
from outagedna.ingest.build import build_inventory
from outagedna.ingest.errors import InputError
from outagedna.models.inventory import Inventory
from tests.conftest import EXAMPLES, REPO_ROOT

ROOT = EXAMPLES / "shop-risky"


@pytest.fixture(scope="module")
def inventory() -> Inventory:
    return build_inventory(
        [ROOT / "k8s", ROOT / "istio"], ROOT / "dependencies.yaml", base=REPO_ROOT
    )


@pytest.fixture
def plan(inventory: Inventory) -> ExperimentPlan:
    return build_plan(inventory, build_graph(inventory), "shop/inventory", None, requests=10)


# --- plan -----------------------------------------------------------------------------


def test_plan_uses_simulation_for_the_chosen_entrypoint(plan: ExperimentPlan) -> None:
    # Same derivation as the simulation tests: 2 healthy, 13 with inventory answering 503.
    assert (plan.simulated_baseline, plan.simulated_under_failure) == (2, 13)
    assert plan.entrypoint == "shop/frontend"
    assert plan.workload.name == "inventory"


@pytest.mark.parametrize(
    ("failed", "message"),
    [
        ("shop/nope", "unknown service"),
        ("ext/card-processor", "external"),
        ("shop/frontend", "entrypoint"),
    ],
)
def test_plan_rejects_unsupported_targets(inventory: Inventory, failed: str, message: str) -> None:
    with pytest.raises(InputError, match=message):
        build_plan(inventory, build_graph(inventory), failed, None)


# --- manifests ------------------------------------------------------------------------


def test_demo_keeps_names_labels_replicas_and_skips_externals(inventory: Inventory) -> None:
    out = m.demo_manifests(inventory, build_graph(inventory), 8080)
    deployments = {d["metadata"]["name"]: d for d in out if d["kind"] == "Deployment"}
    assert sorted(deployments) == ["catalog", "checkout", "frontend", "inventory", "payment"]
    inv = deployments["inventory"]["spec"]
    assert inv["replicas"] == 1 and inv["template"]["metadata"]["labels"] == {"app": "inventory"}
    env = {e["name"]: e["value"] for e in deployments["payment"]["spec"]["template"]["spec"][
        "containers"][0]["env"]}  # fmt: skip
    assert json.loads(env["CALLS"]) == []  # card-processor is external


def test_fault_deployment_does_not_share_a_selector_with_the_original(
    plan: ExperimentPlan,
) -> None:
    d = m.fault_deployment(plan.workload, 8080, 503)
    assert d["spec"]["selector"]["matchLabels"] == {m.FAULT_LABEL: "inventory"}
    labels = d["spec"]["template"]["metadata"]["labels"]
    assert labels["app"] == "inventory"  # the Service still selects it


def test_load_job_has_no_sidecar() -> None:
    job = m.load_job("shop", "http://frontend.shop.svc.cluster.local:8080/", 5)
    annotations = job["spec"]["template"]["metadata"]["annotations"]
    assert annotations == {"sidecar.istio.io/inject": "false"}


# --- runner against a fake kubectl ----------------------------------------------------


class FakeCluster:
    """Records every kubectl call and answers like a cluster would."""

    def __init__(self, labels: dict[str, str] | None = None, fail_job: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.labels = {SANDBOX_LABEL: "true"} if labels is None else labels
        self.fail_job = fail_job
        self.replicas = 1

    def __call__(self, args: list[str], stdin: str | None) -> str:
        self.calls.append(args)
        verb = args[5] if args[3] == "--namespace" else args[3]
        rest = args[6:] if args[3] == "--namespace" else args[4:]
        if verb == "get" and rest[0] == "namespace":
            return json.dumps({"metadata": {"labels": self.labels}})
        if verb == "get" and rest[0] == "deployment":
            return str(self.replicas)
        if verb == "get" and rest[0] == "pods":
            return ""
        if verb == "wait" and self.fail_job:
            raise KubectlError("timed out waiting for the condition")
        if verb == "logs" and rest[0].startswith("job/"):
            return 'OUTAGEDNA_LOAD {"sent": 10, "statuses": {"503": 10}}\n'
        if verb == "logs":
            return "fault server on :8080\n" + f"{MARKER} GET /\n" * 270
        return ""

    def verbs(self) -> list[str]:
        return [" ".join(c[3:]) for c in self.calls]


def _no_sleep(_: float) -> None:
    pass


def test_run_counts_requests_and_rolls_back(plan: ExperimentPlan) -> None:
    fake = FakeCluster()
    result = run_experiment(plan, Kubectl("kind-test", "shop", fake), sleep=_no_sleep)
    assert all(c[:3] == ["kubectl", "--context", "kind-test"] for c in fake.calls)
    assert result.target_requests_received == 270
    assert result.measured_per_request == 27
    assert result.entry_statuses == {"503": 10}
    assert result.rolled_back
    verbs = fake.verbs()
    assert "--namespace shop scale deployment/inventory --replicas=0" in verbs
    assert verbs.index("--namespace shop scale deployment/inventory --replicas=1") > verbs.index(
        "--namespace shop scale deployment/inventory --replicas=0"
    )


def test_run_rolls_back_when_the_load_job_fails(plan: ExperimentPlan) -> None:
    fake = FakeCluster(fail_job=True)
    with pytest.raises(KubectlError):
        run_experiment(plan, Kubectl("kind-test", "shop", fake), sleep=_no_sleep)
    verbs = fake.verbs()
    assert "--namespace shop scale deployment/inventory --replicas=1" in verbs
    assert any("delete deployment outagedna-fault-inventory" in v for v in verbs)


def test_refused_context_never_calls_kubectl(plan: ExperimentPlan) -> None:
    fake = FakeCluster()
    with pytest.raises(SafetyError):
        run_experiment(plan, Kubectl("gke_prod", "shop", fake), sleep=_no_sleep)
    assert fake.calls == []


def test_unlabelled_namespace_only_reads(plan: ExperimentPlan) -> None:
    fake = FakeCluster(labels={})
    with pytest.raises(SafetyError):
        run_experiment(plan, Kubectl("kind-test", "shop", fake), sleep=_no_sleep)
    assert [c[3] for c in fake.calls] == ["get"]


def test_result_file_round_trips(plan: ExperimentPlan, tmp_path: Path) -> None:
    result = run_experiment(plan, Kubectl("kind-test", "shop", FakeCluster()), sleep=_no_sleep)
    path = tmp_path / "r.json"
    path.write_text(result.model_dump_json())
    from outagedna.experiments.findings import load_results

    assert load_results(path) == result
