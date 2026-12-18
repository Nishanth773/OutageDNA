"""Fault server: stands in for the failed service during a sandbox experiment.

Every request is logged as one line starting with OUTAGEDNA_REQUEST so the experiment
can count how many requests reached the failed service. Mode `error` answers every
request with FAULT_STATUS (default 503). Standard library only.
"""

import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MARKER = "OUTAGEDNA_REQUEST"


class Handler(BaseHTTPRequestHandler):
    status = int(os.environ.get("FAULT_STATUS", "503"))

    def _fail(self) -> None:
        print(f"{MARKER} {self.command} {self.path}", flush=True)
        body = b"outagedna fault\n"
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = _fail

    def log_message(self, format: str, *args: object) -> None:
        pass  # only MARKER lines go to stdout


def serve(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"fault server on :{port}, status {Handler.status}", file=sys.stderr, flush=True)
    serve(port).serve_forever()
