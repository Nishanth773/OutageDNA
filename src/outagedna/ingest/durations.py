"""Parse Istio duration strings such as 2s, 500ms, 1m30s, 1.5s."""

import re
from datetime import timedelta

_PART = re.compile(r"(\d+(?:\.\d+)?)(h|ms|us|µs|ns|m|s)")
_UNIT_SECONDS = {
    "h": 3600.0,
    "m": 60.0,
    "s": 1.0,
    "ms": 1e-3,
    "us": 1e-6,
    "µs": 1e-6,
    "ns": 1e-9,
}


def parse_duration(value: object) -> timedelta:
    """Return a timedelta or raise ValueError for anything that is not a duration."""
    if not isinstance(value, str) or not value:
        raise ValueError(f"not a duration: {value!r}")
    pos = 0
    total = 0.0
    for match in _PART.finditer(value):
        if match.start() != pos:
            raise ValueError(f"not a duration: {value!r}")
        total += float(match.group(1)) * _UNIT_SECONDS[match.group(2)]
        pos = match.end()
    if pos != len(value):
        raise ValueError(f"not a duration: {value!r}")
    return timedelta(seconds=total)
