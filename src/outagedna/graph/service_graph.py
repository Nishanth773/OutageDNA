"""ServiceGraph: a typed wrapper over networkx.DiGraph.

Nodes are service ids. Node data lives under the key "data" as a ServiceNode, and
edge data under "data" as a CallEdge, so algorithms stay generic and types stay checked.
"""

from collections.abc import Iterator
from typing import Any

import networkx as nx

from outagedna.models.dependencies import Criticality
from outagedna.models.graph import CallEdge, ServiceNode

DATA = "data"


class ServiceGraph:
    def __init__(self) -> None:
        self._g: Any = nx.DiGraph()

    # construction -----------------------------------------------------------
    def add_node(self, node: ServiceNode) -> None:
        if node.id in self._g:
            raise ValueError(f"duplicate node {node.id}")
        self._g.add_node(node.id, **{DATA: node})

    def add_edge(self, edge: CallEdge) -> None:
        for end in (edge.source, edge.target):
            if end not in self._g:
                raise ValueError(f"edge {edge.source} -> {edge.target}: unknown node {end}")
        self._g.add_edge(edge.source, edge.target, **{DATA: edge})

    # access -------------------------------------------------------------------
    @property
    def nx(self) -> Any:
        """The underlying networkx.DiGraph, for algorithms. Do not mutate."""
        return self._g

    def node(self, node_id: str) -> ServiceNode:
        data: ServiceNode = self._g.nodes[node_id][DATA]
        return data

    def edge(self, source: str, target: str) -> CallEdge:
        data: CallEdge = self._g.edges[source, target][DATA]
        return data

    def has_edge(self, source: str, target: str) -> bool:
        return bool(self._g.has_edge(source, target))

    def nodes(self) -> Iterator[ServiceNode]:
        for node_id in sorted(self._g.nodes):
            yield self.node(node_id)

    def edges(self) -> Iterator[CallEdge]:
        for source, target in sorted(self._g.edges):
            yield self.edge(source, target)

    def callers(self, node_id: str) -> list[str]:
        return sorted(self._g.predecessors(node_id))

    def callees(self, node_id: str) -> list[str]:
        return sorted(self._g.successors(node_id))

    def entrypoints(self) -> list[str]:
        return [n.id for n in self.nodes() if n.is_entrypoint]

    def __len__(self) -> int:
        return int(self._g.number_of_nodes())

    # derived views ----------------------------------------------------------------
    def hard_subgraph(self) -> Any:
        """A read-only networkx view containing only hard-criticality edges."""
        return nx.subgraph_view(
            self._g,
            filter_edge=lambda s, t: self._g.edges[s, t][DATA].criticality == Criticality.HARD,
        )

    def cycles(self) -> list[list[str]]:
        """Strongly connected components with more than one service, sorted."""
        comps = [sorted(c) for c in nx.strongly_connected_components(self._g) if len(c) > 1]
        return sorted(comps)

    def reachable_from_entrypoints(self, hard_only: bool = True) -> set[str]:
        g = self.hard_subgraph() if hard_only else self._g
        seen: set[str] = set()
        for entry in self.entrypoints():
            seen.add(entry)
            seen |= set(nx.descendants(g, entry))
        return seen
