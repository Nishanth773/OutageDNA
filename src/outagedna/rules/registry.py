"""All rules, in report order."""

from outagedna.rules import spof, timeouts
from outagedna.rules.base import Rule

ALL_RULES: list[Rule] = [*spof.RULES, *timeouts.RULES]
