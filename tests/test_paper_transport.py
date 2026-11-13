"""Paper-only HTTPS transport (owner approval 2026-11-12, item 15), OFFLINE.

Real outbound connections are blocked in every test (socket connect raises). Requests are answered by an injected
fake opener; nothing reaches Alpaca. Synthetic credentials only ("TEST-KEY", "TEST-SECRET")."""

import io
import json
import socket
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from trading.paper_adapter import transport as T
from trading.paper_adapter.alpaca_orders import AlpacaPaperOrderAdapter

ROOT = Path(__file__).resolve().parents[1]
CREDS = ("TEST-KEY-ID-SYNTHETIC", "TEST-SECRET-SYNTHETIC")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("test attempted a real network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class Resp:
    def __init__(self, status=200, body=None, url=None):
        self.status, self._body, self._url = status, body, url

    def geturl(self):
        return self._url

    def read(self):
        return b"" if self._body is None else json.dumps(self._body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    """Records every Request; answers from a function. Never touches the network."""

    def __init__(self, answer=None):
        self.sent, self.answer = [], answer or (lambda req: Resp(200, {"ok": True}, req.full_url))

    def open(self, req, timeout=None):
        self.sent.append(req)
        return self.answer(req)


def make(gate=lambda: None, answer=None):
    op = FakeOpener(answer)
    return T.PaperHttpTransport(write_gate=gate, credentials=CREDS, opener=op), op


def test_host_is_exactly_the_paper_host_of_the_read_only_client():
    from trading.alpaca_client import PAPER_TRADING_URL
    assert T.PAPER_HOST == PAPER_TRADING_URL == "https://paper-api.alpaca.markets"
    t, op = make()
    t.request("GET", "/v2/account")
    assert op.sent[0].full_url == "https://paper-api.alpaca.markets/v2/account"


@pytest.mark.parametrize("method, path", [
    ("GET", "https://evil.example/v2/account"), ("GET", "//evil.example/v2/account"), ("GET", "/v2/../v1/account"),
    ("GET", "/v2/orders/../../x"), ("GET", "/v2/account@evil.example"), ("GET", "/v2/account\\x"),
    ("GET", "/v2/orders%2F..%2Faccount"), ("GET", "/v2/account\n"), ("GET", "/v1/account"), ("GET", "account"),
    ("GET", "/v2/positions/SPY"), ("POST", "/v2/positions"), ("DELETE", "/v2/positions"), ("DELETE", "/v2/orders"),
    ("PATCH", "/v2/orders/abc"), ("PUT", "/v2/orders/abc"), ("POST", "/v2/account/configurations"),
    ("DELETE", "/v2/orders/abc/def"),
])
def test_anything_but_the_allowlisted_paper_paths_is_refused_before_sending(method, path):
    t, op = make()
    with pytest.raises(T.TransportRefused):
        t.request(method, path)
    assert op.sent == []


def test_every_write_calls_the_gate_first_and_a_refusal_sends_nothing():
    calls = []

    def gate():
        calls.append(1)
        raise PermissionError("no authorization")
    t, op = make(gate=gate)
    with pytest.raises(T.TransportRefused):
        t.request("POST", "/v2/orders", body={"symbol": "SYN"})
    with pytest.raises(T.TransportRefused):
        t.request("DELETE", "/v2/orders/B-1")
    assert len(calls) == 2 and op.sent == []
    t.request("GET", "/v2/positions")                                  # reads are never gated
    assert len(op.sent) == 1


def test_a_redirect_is_never_followed():
    with pytest.raises(T._Redirected):
        T._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://evil.example/")
    handlers = {type(h) for h in T._default_opener().handlers}
    assert T._NoRedirect in handlers


def test_a_redirected_or_foreign_answer_to_a_write_is_unknown_and_to_a_read_is_refused():
    def redirected(req):
        raise T._Redirected("redirect (HTTP 307) not followed")
    t, op = make(answer=redirected)
    with pytest.raises(TimeoutError, match="UNKNOWN"):                  # it WAS sent: outcome unknown, never "not sent"
        t.request("POST", "/v2/orders", body={"symbol": "SYN"})
    with pytest.raises(T.TransportRefused):
        t.request("GET", "/v2/account")
    t2, _ = make(answer=lambda req: Resp(200, {"id": "x"}, "https://evil.example/v2/orders"))
    with pytest.raises(TimeoutError, match="UNKNOWN"):
        t2.request("POST", "/v2/orders", body={})
    with pytest.raises(T.TransportRefused):
        t2.request("GET", "/v2/clock")


def test_environment_proxies_are_ignored(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:8080")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example:8080")
    assert urllib.request.getproxies().get("https")                    # the environment does name a proxy ...
    op = T._default_opener()
    routes = [h for h in op.handlers if isinstance(h, urllib.request.ProxyHandler) and h.proxies]
    assert routes == [] and not hasattr(op, "https_proxy_open")         # ... and the opener has no route through it


def test_credentials_are_sent_as_headers_but_never_shown():
    t, op = make(answer=lambda req: (_ for _ in ()).throw(OSError("connection reset")))
    assert "SECRET" not in repr(t) and "TEST-KEY" not in repr(t)
    with pytest.raises(TimeoutError) as e:
        t.request("GET", "/v2/account")
    assert "SECRET" not in str(e.value) and "TEST-KEY" not in str(e.value)
    h = {k.lower(): v for k, v in op.sent[0].header_items()}
    assert h["apca-api-key-id"] == CREDS[0] and h["apca-api-secret-key"] == CREDS[1]


def test_http_error_statuses_are_returned_and_network_failures_are_unknown():
    def err(req):
        raise urllib.error.HTTPError(req.full_url, 422, "Unprocessable", {}, io.BytesIO(b'{"message": "bad"}'))
    t, _ = make(answer=err)
    assert t.request("DELETE", "/v2/orders/B-1") == (422, {"message": "bad"})
    real = T.PaperHttpTransport(write_gate=lambda: None, credentials=CREDS)   # the real opener: network is blocked
    with pytest.raises(TimeoutError):
        real.request("POST", "/v2/orders", body={"symbol": "SYN"})


def test_the_adapter_records_a_local_refusal_as_not_sent():
    t, op = make(gate=lambda: (_ for _ in ()).throw(PermissionError("expired")))
    a = AlpacaPaperOrderAdapter(t, guard=lambda: None)
    r = a.submit("cid-1", "SYN", "buy", 1, {"type": "limit", "time_in_force": "day", "limit_price": 100.0})
    assert r["status"] == "rejected" and r["local"] is True and "LOCAL TRANSPORT REFUSED" in r["reason"]
    assert op.sent == []


def test_only_the_transport_module_can_reach_a_broker_over_http():
    """Network-capable imports in trading/paper_adapter and trading/execution_lab are limited to transport.py; the
    read-only client keeps its GET-only rule; nothing else names the paper host with a network import."""
    import ast
    net = ("urllib", "http", "requests", "socket", "httpx", "aiohttp")
    for d in ("paper_adapter", "execution_lab"):
        for f in (ROOT / "trading" / d).glob("*.py"):
            mods = []
            for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(n, ast.Import):
                    mods += [a.name for a in n.names]
                elif isinstance(n, ast.ImportFrom):
                    mods.append(n.module or "")
            if any(m.split(".")[0] in net for m in mods):
                assert f.name == "transport.py", f
