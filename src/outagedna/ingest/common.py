"""Helpers shared by the Kubernetes and Istio parsers."""

from typing import Any

from outagedna.ingest.yaml_loader import LineDict, RawDocument
from outagedna.models.source import Notice, NoticeLevel, SourceRef


class ParseProblem(Exception):
    """A single object could not be understood. Reported as a notice, not fatal."""

    def __init__(self, message: str, line: int | None = None) -> None:
        super().__init__(message)
        self.line = line


def mapping(value: Any, *, where: str, line: int | None = None) -> LineDict:
    if value is None:
        return LineDict()
    if not isinstance(value, LineDict):
        raise ParseProblem(f"{where} must be a mapping", line)
    return value


def str_map(value: Any, *, where: str, line: int | None = None) -> dict[str, str]:
    m = mapping(value, where=where, line=line)
    return {str(k): str(v) for k, v in m.items()}


def source_of(doc: RawDocument, node: LineDict | None = None, key: str | None = None) -> SourceRef:
    meta = doc.data.get("metadata")
    name = meta.get("name") if isinstance(meta, dict) else None
    ns = meta.get("namespace") if isinstance(meta, dict) else None
    if node is not None and key is not None:
        line = node.line_of(key)
    elif node is not None:
        line = node.line
    else:
        line = doc.line
    return SourceRef(
        file=doc.path,
        line=line,
        kind=str(doc.data.get("kind")) if doc.data.get("kind") is not None else None,
        name=str(name) if name is not None else None,
        namespace=str(ns) if ns is not None else None,
    )


def metadata(doc: RawDocument, default_namespace: str) -> tuple[str, str]:
    meta = mapping(doc.data.get("metadata"), where="metadata", line=doc.line)
    name = meta.get("name")
    if not isinstance(name, str) or not name:
        raise ParseProblem("metadata.name is missing", meta.line or doc.line)
    namespace = meta.get("namespace") or default_namespace
    return name, str(namespace)


def notice(level: NoticeLevel, code: str, message: str, source: SourceRef | None) -> Notice:
    return Notice(level=level, code=code, message=message, source=source)
