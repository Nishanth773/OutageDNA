"""Run the pod scripts locally on 127.0.0.1: the relay, fault server and load generator."""

import contextlib
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer

import pytest

from outagedna.experiments.scripts import fault_server, load, relay


@contextlib.contextmanager
def running(server: ThreadingHTTPServer) -> Iterator[str]:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def _server(module: object) -> ThreadingHTTPServer:
    srv = module.serve(0)  # type: ignore[attr-defined]
    srv.server_address = ("127.0.0.1", srv.server_address[1])
    return srv


def test_fault_server_logs_each_request_and_fails(capsys: pytest.CaptureFixture[str]) -> None:
    with running(_server(fault_server)) as url:
        assert load.one(url, timeout=5) == "503"
        assert load.one(url, timeout=5) == "503"
    out = capsys.readouterr().out
    assert out.count(fault_server.MARKER) == 2


def test_relay_retries_in_app_code_and_fails_on_hard_call(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with running(_server(fault_server)) as fault_url:
        calls = [{"url": fault_url, "hard": True, "app_retries": 2}]
        monkeypatch.setattr(relay.Handler, "calls", calls)
        with running(_server(relay)) as relay_url:
            result = load.run(relay_url, requests=3, timeout=5)
    assert result == {"sent": 3, "statuses": {"503": 3}}
    # 3 user requests x (1 + 2 app retries) = 9 requests at the failed service.
    assert capsys.readouterr().out.count(fault_server.MARKER) == 9


def test_relay_passes_app_timeout_to_each_try(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[float] = []

    def fake_call_ok(url: str, timeout: float = relay.CALL_TIMEOUT_SECONDS) -> bool:
        seen.append(timeout)
        return False

    monkeypatch.setattr(relay, "call_ok", fake_call_ok)
    calls = [{"url": "http://x", "hard": True, "app_retries": 1, "app_timeout_s": 2.5}]
    assert relay.handle(calls) == 503
    assert seen == [2.5, 2.5]
    seen.clear()
    relay.handle([{"url": "http://x", "hard": False}])
    assert seen == [relay.CALL_TIMEOUT_SECONDS]


def test_relay_soft_call_failure_still_answers_200(monkeypatch: pytest.MonkeyPatch) -> None:
    with running(_server(fault_server)) as fault_url:
        monkeypatch.setattr(relay.Handler, "calls", [{"url": fault_url, "hard": False}])
        with running(_server(relay)) as relay_url:
            assert load.run(relay_url, requests=1, timeout=5)["statuses"] == {"200": 1}


def test_load_reports_no_response_for_closed_port() -> None:
    srv = _server(fault_server)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.server_close()
    assert load.one(url, timeout=2) == "no_response"
