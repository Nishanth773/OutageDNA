"""Plain-text rendering of an Inventory for `outagedna validate`."""

from datetime import timedelta

from outagedna.ingest.hosts import internal_id
from outagedna.models.inventory import Inventory, Origin


def _dur(value: timedelta | None) -> str:
    if value is None:
        return "none"
    seconds = value.total_seconds()
    return f"{seconds * 1000:g}ms" if seconds < 1 else f"{seconds:g}s"


def render_inventory(inv: Inventory) -> str:
    deps = inv.dependencies.spec
    lines: list[str] = []
    add = lines.append
    add(f"Dependency file: {inv.dependencies_source} ({inv.dependencies.metadata.name})")
    add(f"  entrypoints: {', '.join(deps.entrypoints)}")
    calls = sum(len(s.calls) for s in deps.services)
    internal = len(inv.dependencies.internal_services())
    add(f"  {internal} internal services, {len(deps.externals)} external, {calls} calls")
    add("")
    add("Workloads")
    for w in sorted(inv.workloads, key=lambda w: (w.namespace, w.name)):
        note = " (Kubernetes default)" if w.replicas_origin == Origin.PLATFORM_DEFAULT else ""
        spread = "spread" if w.has_spread else "no spread"
        add(
            f"  {w.kind:<11} {internal_id(w.namespace, w.name):<24} replicas={w.replicas}{note}, "
            f"{spread}  [{w.source.short()}]"
        )
    for a in sorted(inv.autoscalers, key=lambda a: (a.namespace, a.name)):
        add(
            f"  HPA         {internal_id(a.namespace, a.name):<24} -> {a.target_kind}/"
            f"{a.target_name} minReplicas={a.min_replicas}  [{a.source.short()}]"
        )
    for p in sorted(inv.disruption_budgets, key=lambda p: (p.namespace, p.name)):
        add(f"  PDB         {internal_id(p.namespace, p.name):<24} [{p.source.short()}]")
    add("")
    add("Istio HTTP routes")
    if not inv.virtual_services:
        add("  none")
    for vs in sorted(inv.virtual_services, key=lambda v: (v.namespace, v.name)):
        for r in vs.http:
            if r.retries is None:
                retry = "retries=mesh default"
            else:
                retry = (
                    f"retries={r.retries.attempts} perTry={_dur(r.retries.per_try_timeout)} "
                    f"on={r.retries.retry_on}"
                )
            match = " (match not evaluated)" if r.has_match else ""
            add(
                f"  {','.join(vs.hosts):<28} timeout={_dur(r.timeout)} {retry}{match}  "
                f"[{r.source.short()}]"
            )
    add("")
    add("Istio destination rules")
    if not inv.destination_rules:
        add("  none")
    for dr in sorted(inv.destination_rules, key=lambda d: (d.namespace, d.name)):
        budget = "unset" if dr.max_retries is None else str(dr.max_retries)
        add(
            f"  {dr.host:<28} outlierDetection={'yes' if dr.has_outlier_detection else 'no'} "
            f"maxRetries={budget}  [{dr.source.short()}]"
        )
    add("")
    if inv.notices:
        add("Notices")
        for n in inv.notices:
            where = f"  [{n.source.short()}]" if n.source else ""
            add(f"  {n.level.value.upper():<7} {n.code}: {n.message}{where}")
    else:
        add("Notices: none")
    return "\n".join(lines)
