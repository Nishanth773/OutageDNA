"""Safe multi-document YAML loading that keeps line numbers.

Every mapping is loaded as a LineDict, which remembers the 1-based line where the
mapping starts and where each of its keys appears. Only yaml.SafeLoader is used.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from outagedna.ingest.errors import InputError

YAML_SUFFIXES = (".yaml", ".yml")


class LineDict(dict[str, Any]):
    """A dict that knows the source lines of itself and its keys."""

    line: int = 0
    key_lines: dict[str, int]

    def __init__(self) -> None:
        super().__init__()
        self.key_lines = {}

    def line_of(self, key: str) -> int:
        return self.key_lines.get(key, self.line)


class _LineLoader(yaml.SafeLoader):
    pass


def _construct_mapping(loader: _LineLoader, node: yaml.MappingNode) -> LineDict:
    loader.flatten_mapping(node)
    result = LineDict()
    result.line = node.start_mark.line + 1
    for key_node, value_node in node.value:
        if not isinstance(key_node, yaml.ScalarNode):
            # e.g. `name: {{ .Values.name }}` from an unrendered Helm template
            raise yaml.constructor.ConstructorError(
                None, None, "found a non-scalar mapping key", key_node.start_mark
            )
        key = str(loader.construct_object(key_node, deep=True))
        result[key] = loader.construct_object(value_node, deep=True)
        result.key_lines[key] = key_node.start_mark.line + 1
    return result


_LineLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


@dataclass(frozen=True)
class RawDocument:
    path: str
    index: int  # position within a multi-document file, 0-based
    data: LineDict

    @property
    def line(self) -> int:
        return self.data.line


def _looks_like_template(text: str) -> bool:
    return "{{" in text and "}}" in text


def load_file(path: Path, display_path: str | None = None) -> list[RawDocument]:
    shown = display_path or str(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"{shown}: cannot read file ({exc.strerror})") from exc
    try:
        loaded = list(yaml.load_all(text, Loader=_LineLoader))
    except yaml.YAMLError as exc:
        hint = ""
        if _looks_like_template(text):
            hint = (
                " The file looks like an unrendered Helm or Go template; "
                "run `helm template` or `kustomize build` first."
            )
        mark = getattr(exc, "problem_mark", None)
        where = f"{shown}:{mark.line + 1}" if mark is not None else shown
        raise InputError(f"{where}: invalid YAML.{hint}") from exc
    docs: list[RawDocument] = []
    for index, data in enumerate(loaded):
        if data is None:
            continue
        if not isinstance(data, LineDict):
            raise InputError(f"{shown}: document {index + 1} is not a mapping")
        docs.append(RawDocument(path=shown, index=index, data=data))
    return docs


def iter_yaml_files(paths: Iterable[Path]) -> Iterator[Path]:
    """Yield YAML files from files and directories, in a stable sorted order."""
    for path in paths:
        if path.is_dir():
            yield from sorted(p for p in path.rglob("*") if p.suffix in YAML_SUFFIXES)
        elif path.is_file():
            yield path
        else:
            raise InputError(f"{path}: no such file or directory")


def load_paths(paths: Iterable[Path], base: Path | None = None) -> list[RawDocument]:
    docs: list[RawDocument] = []
    for file in iter_yaml_files(paths):
        shown = (
            file.relative_to(base).as_posix()
            if base and file.is_relative_to(base)
            else file.as_posix()
        )
        docs.extend(load_file(file, shown))
    return docs
