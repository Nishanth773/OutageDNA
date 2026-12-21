"""Render a ServiceGraph as text, JSON or Graphviz DOT."""

import json
from datetime import timedelta
from typing import Any

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.dependencies import Criticality
from outagedna.models.graph import CallEdge, ServiceNode
from outagedna.models.inventory import Origin

GRAPH_SCHEMA_VERSION = "1"


def _dur(value: timedelta | None) -> str:
    if value is None:
        return "none"
    seconds = value.total_seconds()
    return f"{seconds * 1000:g}ms" if seconds < 1 else f"{seconds:g}s"


def _seconds(value: timedelta | None) -> float | None:
    return None if value is None else value.total_seconds()


def _mark(origin: Origin) -> str:
    return {Origin.EXPLICIT: "", Origin.PLATFORM_DEFAULT: "*", Origin.UNKNOWN: "?"}[origin]


def _node_line(n: ServiceNode) -> str:
    tags = []
    if n.is_entrypoint:
        tags.append("entrypoint")
    if n.kind == "external":
        tags.append("external")
    else:
        min_r = n.effective_min_replicas
        tags.append(f"min replicas {'unknown' if min_r is None else min_r}")
        tags.append("pdb" if n.has_pdb else "no pdb")
        tags.append("spread" if n.has_spread else "no spread")
    return f"  {n.id:<24} {', '.join(tags)}"


def _edge_line(e: CallEdge) -> str:
    retry = e.mesh_retries
    app = f" x app {1 + e.app_retry_attempts}" if e.app_retry_attempts else ""
    budget = "unlimited*" if e.max_retries_origin != Origin.EXPLICIT else str(e.max_retries)
    certainty = " [policy uncertain]" if e.policy_origin == Origin.UNKNOWN else ""
    kind = f"{e.criticality.value}, fallback {e.fallback.value}"
    return (
        f"  {e.source} -> {e.target} ({kind}){certainty}\n"
        f"      tries {e.tries} (mesh {1 + retry.attempts}{_mark(retry.origin)}{app}), "
        f"retry on {retry.retry_on}\n"
        f"      timeout {_dur(e.timeout)}{_mark(e.timeout_origin)}, "
        f"per-try {_dur(retry.per_try_timeout)}, "
        + (f"app timeout {_dur(e.app_timeout)}, " if e.app_timeout is not None else "")
        + f"worst case {_dur(e.worst_case_latency)}\n"
        f"      outlier detection {'yes' if e.has_outlier_detection else 'no'}, "
        f"retry budget {budget}"
    )


def render_text(graph: ServiceGraph) -> str:
    lines = [f"Services ({len(graph)})"]
    lines += [_node_line(n) for n in graph.nodes()]
    lines.append("")
    lines.append("Calls")
    lines += [_edge_line(e) for e in graph.edges()]
    for e in graph.edges():
        for note in e.notes:
            lines.append(f"  note: {e.source} -> {e.target}: {note}")
    cycles = graph.cycles()
    lines.append("")
    lines.append("Cycles: " + ("; ".join(" <-> ".join(c) for c in cycles) if cycles else "none"))
    lines.append("")
    lines.append("* Istio or Kubernetes default (not set in YAML)   ? uncertain (match conditions)")
    return "\n".join(lines)


def to_dict(graph: ServiceGraph) -> dict[str, Any]:
    nodes = []
    for n in graph.nodes():
        d = n.model_dump(mode="json")
        d["effective_min_replicas"] = n.effective_min_replicas
        nodes.append(d)
    edges = []
    for e in graph.edges():
        d = e.model_dump(mode="json")
        d["timeout"] = _seconds(e.timeout)
        d["app_timeout"] = _seconds(e.app_timeout)
        d["mesh_retries"]["per_try_timeout"] = _seconds(e.mesh_retries.per_try_timeout)
        d["tries"] = e.tries
        d["worst_case_latency"] = _seconds(e.worst_case_latency)
        edges.append(d)
    return {
        "schema_version": GRAPH_SCHEMA_VERSION,
        "durations_in": "seconds",
        "nodes": nodes,
        "edges": edges,
        "cycles": graph.cycles(),
    }


def render_json(graph: ServiceGraph) -> str:
    return json.dumps(to_dict(graph), indent=2, sort_keys=True)


def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_dot(graph: ServiceGraph) -> str:
    out = ["digraph outagedna {", "  rankdir=LR;", "  node [shape=box, fontname=Helvetica];"]
    for n in graph.nodes():
        attrs = []
        label = n.id
        if n.kind == "internal":
            min_r = n.effective_min_replicas
            label += f"\\nmin replicas {'?' if min_r is None else min_r}"
        if n.kind == "external":
            attrs.append("style=dashed")
        if n.is_entrypoint:
            attrs.append("penwidth=2")
        attrs.insert(0, f"label={_q(label)}")
        out.append(f"  {_q(n.id)} [{', '.join(attrs)}];")
    for e in graph.edges():
        label = f"x{e.tries}, timeout {_dur(e.timeout)}"
        style = "" if e.criticality == Criticality.HARD else ", style=dashed"
        out.append(f"  {_q(e.source)} -> {_q(e.target)} [label={_q(label)}{style}];")
    out.append("}")
    return "\n".join(out)
