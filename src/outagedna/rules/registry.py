"""All rules, in report order."""

from outagedna.rules import retry_storm, spof, timeouts
from outagedna.rules.base import Rule

ALL_RULES: list[Rule] = [*retry_storm.RULES, *spof.RULES, *timeouts.RULES]
