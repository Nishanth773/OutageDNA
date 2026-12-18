"""Run one retry-storm experiment in a sandbox and roll it back.

Steps: safety gate; record the target's replicas; put a fault server behind the target's
Service and scale the real pods to 0; send N requests to the entrypoint from a Job with no
sidecar; count the requests the fault server received; always restore the target, in a
`finally` block, whatever happened.
"""

import datetime
import json
import time
from collections.abc import Callable
from dataclasses import dataclass

from outagedna import __version__
from outagedna.experiments import manifests as m
from outagedna.experiments.kube import Kubectl, KubectlError
from outagedna.experiments.safety import check_sandbox, check_target
from outagedna.experiments.scripts.fault_server import MARKER as FAULT_MARKER
from outagedna.experiments.scripts.load import MARKER as LOAD_MARKER
from outagedna.models.experiment import ExperimentResult
from outagedna.models.inventory import Workload


@dataclass(frozen=True)
class ExperimentPlan:
    failed_service: str
    workload: Workload  # the target's Deployment
    entrypoint: str
    port: int
    requests: int
    fault_status: int
    simulated_baseline: float
    simulated_under_failure: float
    rollout_timeout_seconds: int = 180
    load_timeout_seconds: int = 600


def _now() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def _parse_load(logs: str) -> dict[str, int]:
    for line in logs.splitlines():
        if line.startswith(LOAD_MARKER):
            data = json.loads(line[len(LOAD_MARKER) :])
            return {str(k): int(v) for k, v in data["statuses"].items()}
    raise KubectlError("load job finished without a result line")


def _real_pod_selector(workload: Workload) -> str:
    labels = [f"{k}={v}" for k, v in sorted(workload.pod_labels.items())]
    return ",".join([*labels, f"!{m.FAULT_LABEL}"])


def run_experiment(
    plan: ExperimentPlan,
    kubectl: Kubectl,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = lambda _: None,
) -> ExperimentResult:
    w = plan.workload
    if w.kind != "Deployment":
        raise KubectlError(f"{w.kind} targets are not supported; only Deployments")
    check_target(kubectl.context, kubectl.namespace)  # before touching the cluster at all
    check_sandbox(kubectl.context, kubectl.namespace, kubectl.namespace_labels())
    if w.namespace != kubectl.namespace:
        raise KubectlError(f"target is in namespace {w.namespace}, not {kubectl.namespace}")

    started = _now()
    original = kubectl.deployment_replicas(w.name)
    fault_name = m.fault_deployment_name(w)
    rolled_back = False
    notes: list[str] = []
    try:
        log(f"apply fault server {fault_name}")
        kubectl.delete("job", m.LOAD_JOB)
        kubectl.apply(
            m.to_yaml(
                [
                    m.scripts_configmap(w.namespace),
                    m.fault_deployment(w, plan.port, plan.fault_status),
                ]
            )
        )
        kubectl.rollout_status(fault_name, plan.rollout_timeout_seconds)
        log(f"scale {w.name} from {original} to 0")
        kubectl.scale(w.name, 0)
        selector = _real_pod_selector(w)
        for _ in range(plan.rollout_timeout_seconds):
            if not kubectl.pod_names(selector):
                break
            sleep(1)
        else:
            raise KubectlError(f"pods of {w.name} did not terminate in time")
        sleep(5)  # let endpoints and sidecars see the change
        log(f"send {plan.requests} requests to {plan.entrypoint}")
        url = m.service_url(plan.entrypoint, plan.port)
        kubectl.apply(m.to_yaml([m.load_job(w.namespace, url, plan.requests)]))
        kubectl.wait_job_complete(m.LOAD_JOB, plan.load_timeout_seconds)
        statuses = _parse_load(kubectl.logs(f"job/{m.LOAD_JOB}"))
        fault_logs = kubectl.logs(f"deployment/{fault_name}", container="fault")
        received = sum(1 for line in fault_logs.splitlines() if line.startswith(FAULT_MARKER))
    finally:
        # The scripts ConfigMap stays: the demo app's pods mount it too.
        log(f"roll back: scale {w.name} to {original}, remove fault server and load job")
        errors = []
        steps: list[Callable[[], None]] = [
            lambda: kubectl.scale(w.name, original),
            lambda: kubectl.delete("deployment", fault_name),
            lambda: kubectl.delete("job", m.LOAD_JOB),
        ]
        for step in steps:
            try:
                step()
            except KubectlError as exc:
                errors.append(str(exc))
        if original:
            try:
                kubectl.rollout_status(w.name, plan.rollout_timeout_seconds)
            except KubectlError as exc:
                errors.append(str(exc))
        rolled_back = not errors
        if errors:
            log("ROLLBACK INCOMPLETE: " + "; ".join(errors))
    if not rolled_back:
        notes.append("rollback reported errors; check the sandbox namespace")
    return ExperimentResult(
        tool_version=__version__,
        started_at=started,
        finished_at=_now(),
        context=kubectl.context,
        namespace=kubectl.namespace,
        failed_service=plan.failed_service,
        fault_status=plan.fault_status,
        entrypoint=plan.entrypoint,
        requests_sent=plan.requests,
        entry_statuses=statuses,
        target_requests_received=received,
        simulated_baseline=plan.simulated_baseline,
        simulated_under_failure=plan.simulated_under_failure,
        rolled_back=rolled_back,
        notes=notes,
    )
