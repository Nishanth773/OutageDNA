"""Load generator for sandbox experiments: REQUESTS sequential GETs to ENTRY_URL.

Prints one line: OUTAGEDNA_LOAD {"sent": N, "statuses": {"200": n, ...}}. Standard library
only.
"""

import json
import os
import urllib.error
import urllib.request

MARKER = "OUTAGEDNA_LOAD"


def one(url: str, timeout: float) -> str:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return str(resp.status)
    except urllib.error.HTTPError as exc:
        return str(exc.code)
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return "no_response"


def run(url: str, requests: int, timeout: float) -> dict[str, object]:
    statuses: dict[str, int] = {}
    for _ in range(requests):
        code = one(url, timeout)
        statuses[code] = statuses.get(code, 0) + 1
    return {"sent": requests, "statuses": dict(sorted(statuses.items()))}


if __name__ == "__main__":
    result = run(
        os.environ["ENTRY_URL"],
        int(os.environ.get("REQUESTS", "20")),
        float(os.environ.get("TIMEOUT_SECONDS", "120")),
    )
    print(f"{MARKER} {json.dumps(result)}", flush=True)
