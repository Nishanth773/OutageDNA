"""Where a piece of data came from, so every finding can point at exact YAML."""

from enum import StrEnum

from outagedna.models.base import FrozenModel


class SourceRef(FrozenModel):
    """A location in an input file. Lines are 1-based."""

    file: str
    line: int
    kind: str | None = None
    name: str | None = None
    namespace: str | None = None

    def short(self) -> str:
        return f"{self.file}:{self.line}"


class NoticeLevel(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class Notice(FrozenModel):
    """Something the ingest layer wants the user to know. Not a risk finding."""

    level: NoticeLevel
    code: str
    message: str
    source: SourceRef | None = None
