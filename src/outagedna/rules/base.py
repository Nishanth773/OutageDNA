"""Rule protocol, shared helpers and the rule registry."""

from collections.abc import Callable
from dataclasses import dataclass

from outagedna.graph.service_graph import ServiceGraph
from outagedna.models.dependencies import Criticality
from outagedna.models.findings import Finding
from outagedna.models.graph import CallEdge


@dataclass(frozen=True)
class RuleConfig:
    """Thresholds and switches. Defaults are documented in docs/rules.md."""

    disabled_rules: frozenset[str] = frozenset()
    # ODNA-R001: worst-case requests reaching one service per user request.
    amplification_medium: int = 9
    amplification_high: int = 27


@dataclass(frozen=True)
class Rule:
    rule_id: str
    title: str
    check: Callable[[ServiceGraph, RuleConfig], list[Finding]]


def user_path_edges(graph: ServiceGraph) -> list[CallEdge]:
    """Hard edges whose caller is reachable from an entrypoint through hard edges.

    Failure on these edges can reach a user. Soft edges with a fallback cannot.
    """
    reachable = graph.reachable_from_entrypoints(hard_only=True)
    return [e for e in graph.edges() if e.criticality == Criticality.HARD and e.source in reachable]


def run_rules(graph: ServiceGraph, rules: list[Rule], config: RuleConfig) -> list[Finding]:
    findings: list[Finding] = []
    for rule in rules:
        if rule.rule_id in config.disabled_rules:
            continue
        findings.extend(rule.check(graph, config))
    return sorted(findings, key=lambda f: f.sort_key())
