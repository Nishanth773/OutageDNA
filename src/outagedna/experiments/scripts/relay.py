"""Demo relay service for sandbox experiments.

Implements one service from dependencies.yaml: for every request it makes each configured
call in order, retrying in application code `app_retries` times, and answers 503 if a hard
call still fails. Mesh retries and timeouts come from the Istio sidecar, not from here.
Configuration comes from the CALLS environment variable, a JSON list of
{"url": ..., "hard": bool, "app_retries": int, "app_timeout_s": float | null}.
Standard library only.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CALL_TIMEOUT_SECONDS = 60.0  # the mesh, not the app, is expected to bound calls


def call_ok(url: str, timeout: float = CALL_TIMEOUT_SECONDS) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return bool(200 <= resp.status < 300)
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return False


def handle(calls: list[dict[str, object]]) -> int:
    failed_hard = False
    for call in calls:
        tries = 1 + int(call.get("app_retries", 0))  # type: ignore[call-overload]
        app_timeout = call.get("app_timeout_s")
        timeout = float(app_timeout) if app_timeout else CALL_TIMEOUT_SECONDS  # type: ignore[arg-type]
        ok = any(call_ok(str(call["url"]), timeout) for _ in range(tries))
        if not ok and call.get("hard", True):
            failed_hard = True  # keep making the other calls, like the simulation model
    return 503 if failed_hard else 200


class Handler(BaseHTTPRequestHandler):
    calls: list[dict[str, object]] = json.loads(os.environ.get("CALLS", "[]"))

    def do_GET(self) -> None:
        status = handle(self.calls)
        body = b"ok\n" if status == 200 else b"dependency failed\n"
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def serve(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"relay on :{port} with {len(Handler.calls)} calls", file=sys.stderr, flush=True)
    serve(port).serve_forever()
