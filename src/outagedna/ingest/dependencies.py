"""Load and validate the supplementary dependencies.yaml file."""

from pathlib import Path
from typing import Any

from pydantic import ValidationError

from outagedna.ingest.errors import InputError
from outagedna.ingest.yaml_loader import LineDict, load_file
from outagedna.models.dependencies import ServiceDependencies


def _line_for(data: Any, loc: tuple[int | str, ...]) -> int | None:
    """Walk the loaded YAML along a Pydantic error location to find a line number."""
    line: int | None = data.line if isinstance(data, LineDict) else None
    node = data
    for part in loc:
        if isinstance(node, LineDict) and isinstance(part, str) and part in node:
            line = node.line_of(part)
            node = node[part]
        elif isinstance(node, list) and isinstance(part, int) and 0 <= part < len(node):
            node = node[part]
            if isinstance(node, LineDict):
                line = node.line
        else:
            break
    return line


def load_dependencies(path: Path, display_path: str | None = None) -> ServiceDependencies:
    shown = display_path or str(path)
    docs = load_file(path, shown)
    if len(docs) != 1:
        raise InputError(f"{shown}: expected exactly one YAML document, found {len(docs)}")
    data = docs[0].data
    try:
        return ServiceDependencies.model_validate(data)
    except ValidationError as exc:
        problems = []
        for err in exc.errors():
            loc = tuple(err["loc"])
            line = _line_for(data, loc)
            where = f"{shown}:{line}" if line else shown
            field = ".".join(str(p) for p in loc) or "(file)"
            problems.append(f"{where}: {field}: {err['msg']}")
        raise InputError("invalid dependency file:\n  " + "\n  ".join(problems)) from exc
