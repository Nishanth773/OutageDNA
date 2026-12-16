"""All rules, in report order."""

from outagedna.rules import timeouts
from outagedna.rules.base import Rule

ALL_RULES: list[Rule] = [*timeouts.RULES]
