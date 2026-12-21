"""Build an experiment plan from the inputs and the simulation. No cluster access."""

from outagedna.experiments.manifests import find_workload
from outagedna.experiments.runner import ExperimentPlan
from outagedna.graph.service_graph import ServiceGraph
from outagedna.ingest.errors import InputError
from outagedna.models.graph import NodeKind
from outagedna.models.inventory import Inventory
from outagedna.simulation.model import FailureMode, simulate


def build_plan(
    inventory: Inventory,
    graph: ServiceGraph,
    failed: str,
    entrypoint: str | None,
    *,
    port: int = 8080,
    requests: int = 20,
    fault_status: int = 503,
) -> ExperimentPlan:
    known = {n.id for n in graph.nodes()}
    if failed not in known:
        raise InputError(f"unknown service {failed!r}; known: {', '.join(sorted(known))}")
    node = graph.node(failed)
    if node.kind != NodeKind.INTERNAL:
        raise InputError(f"{failed} is external; experiments can only fail internal services")
    if node.is_entrypoint:
        raise InputError(f"{failed} is an entrypoint; fail a service it depends on instead")
    workload = find_workload(inventory, failed)
    if workload is None or workload.kind != "Deployment":
        raise InputError(f"no Deployment found behind the Service for {failed}")
    entries = graph.entrypoints()
    if entrypoint is None:
        if len(entries) != 1:
            raise InputError(f"choose an entrypoint with --entry: {', '.join(entries)}")
        entrypoint = entries[0]
    if entrypoint not in entries:
        raise InputError(f"{entrypoint} is not an entrypoint: {', '.join(entries)}")
    if not 1 <= requests <= 1000:
        raise InputError("--requests must be between 1 and 1000")
    scenario = simulate(graph, failed, FailureMode.ERROR, [entrypoint], status=fault_status)
    load = scenario.load(failed)
    if load is None or load.baseline == 0:
        raise InputError(f"{failed} is not reached from {entrypoint}")
    return ExperimentPlan(
        failed_service=failed,
        workload=workload,
        entrypoint=entrypoint,
        port=port,
        requests=requests,
        fault_status=fault_status,
        simulated_baseline=load.baseline,
        simulated_under_failure=load.under_failure,
    )
