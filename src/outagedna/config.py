"""Load outagedna.toml: rule thresholds, disabled rules and suppressions.

Example:

    [rules]
    disabled = ["ODNA-S003"]
    amplification_medium = 9
    amplification_high = 27

    [[suppressions]]
    rule = "ODNA-S004"
    services = ["ext/card-processor"]
    reason = "Card processor has a contractual 99.99% SLA; fallback tracked in SHOP-142"
"""

import tomllib
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from outagedna.ingest.errors import InputError
from outagedna.models.findings import Finding
from outagedna.rules.base import RuleConfig

_RULE_ID = r"^ODNA-[A-Z][0-9]{3}$"


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RulesSection(_Strict):
    disabled: list[str] = Field(default_factory=list)
    amplification_medium: int = Field(default=RuleConfig.amplification_medium, ge=2)
    amplification_high: int = Field(default=RuleConfig.amplification_high, ge=2)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.amplification_high < self.amplification_medium:
            raise ValueError("amplification_high must be >= amplification_medium")
        return self


class Suppression(_Strict):
    """Hide matching findings from the exit code. They stay visible in the report."""

    rule: str = Field(pattern=_RULE_ID)
    services: list[str] = Field(min_length=1)
    reason: str = Field(min_length=10)

    def matches(self, finding: Finding) -> bool:
        return finding.rule_id == self.rule and set(self.services) <= set(finding.affected_services)


class OutageDnaConfig(_Strict):
    rules: RulesSection = Field(default_factory=RulesSection)
    suppressions: list[Suppression] = Field(default_factory=list)

    def rule_config(self, extra_disabled: list[str] | None = None) -> RuleConfig:
        return RuleConfig(
            disabled_rules=frozenset([*self.rules.disabled, *(extra_disabled or [])]),
            amplification_medium=self.rules.amplification_medium,
            amplification_high=self.rules.amplification_high,
        )


def load_config(path: Path | None) -> OutageDnaConfig:
    if path is None:
        return OutageDnaConfig()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InputError(f"{path}: cannot read config ({exc.strerror})") from exc
    except tomllib.TOMLDecodeError as exc:
        raise InputError(f"{path}: invalid TOML: {exc}") from exc
    try:
        return OutageDnaConfig.model_validate(data)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(p) for p in e['loc']) or '(file)'}: {e['msg']}" for e in exc.errors()
        ]
        raise InputError(f"{path}: invalid config:\n  " + "\n  ".join(problems)) from exc
