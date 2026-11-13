"""Paper-only HTTPS transport for the order adapter (owner approval 2026-11-12, item 15: BUILD AND TEST OFFLINE ONLY).

This is the ONLY module in the project that can send an HTTP request to a broker write endpoint. It does nothing until a
supervised session constructs it with the owner's written authorization in force (see `session.py`), and every write
is refused unless the injected write gate passes immediately before it.

Restrictions (each tested in tests/test_paper_transport.py with outbound connections blocked):
- **Exact host:** `https://paper-api.alpaca.markets` (the same constant as `trading.alpaca_client.PAPER_TRADING_URL`).
  The URL is built here from a fixed base; callers pass only a path. Absolute URLs, other schemes or hosts, `..`,
  `//`, `@`, backslashes, control characters and percent-encoding in the path are refused.
- **Path allowlist:** only the Trading API paths the adapter uses (orders, order by client order id, positions,
  account, fill activities, clock). Writes: POST /v2/orders and DELETE /v2/orders/{id} only.
- **No redirects:** a redirect is never followed, and the final URL must still be the paper host. Because the
  request was already sent, a redirect or a foreign final URL on a WRITE is an UNKNOWN outcome (never "not sent");
  on a read it is a refusal.
- **No proxies from the environment:** a proxy could route the request elsewhere.
- **Write gate:** every POST and DELETE first calls the injected `write_gate()`. Any exception refuses the write;
  nothing is sent.
- **Credentials:** read from the environment or the git-ignored .env by the existing loader, held only in request
  headers, never in `repr`, errors, logs or return values.
- **Outcome:** any network failure on a write is reported as a timeout (outcome UNKNOWN, never resubmitted).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from trading.paper_adapter.alpaca_orders import LocallyRefused

PAPER_HOST = "https://paper-api.alpaca.markets"
_NETLOC = "paper-api.alpaca.markets"
_ID = r"[A-Za-z0-9-]{1,64}"
_GET_PATHS = re.compile(rf"^/v2/(orders|orders:by_client_order_id|orders/{_ID}|positions|account|"
                        r"account/activities/FILL|clock)$")
_WRITE_PATHS = {"POST": re.compile(r"^/v2/orders$"), "DELETE": re.compile(rf"^/v2/orders/{_ID}$")}
_BAD_IN_PATH = re.compile(r"(://|\.\.|//|@|\\|%|[\x00-\x20\x7f])")


class TransportRefused(LocallyRefused):
    """The request was refused locally: nothing was sent."""


class _Redirected(Exception):
    """The server answered with a redirect. The request WAS sent; the redirect is not followed."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):          # never follow a redirect
        raise _Redirected(f"redirect (HTTP {code}) not followed; the paper host must answer directly")


def _default_opener():
    # ProxyHandler({}) ignores proxy settings from the environment; _NoRedirect refuses redirects.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def check_request(method: str, path: str) -> None:
    """Raise TransportRefused unless (method, path) is an allowed Trading API call on the paper host."""
    if method not in ("GET", "POST", "DELETE"):
        raise TransportRefused(f"method {method!r} not allowed")
    if not isinstance(path, str) or not path.startswith("/v2/") or _BAD_IN_PATH.search(path):
        raise TransportRefused("path refused: only plain /v2/ paths on the paper host")
    ok = _GET_PATHS.match(path) if method == "GET" else _WRITE_PATHS[method].match(path)
    if not ok:
        raise TransportRefused(f"{method} {path} is not on the allowlist")


class PaperHttpTransport:
    """`request(method, path, params, body) -> (status, json)` over HTTPS to the paper host only."""

    host = PAPER_HOST

    def __init__(self, *, write_gate, credentials: tuple[str, str] | None = None, opener=None, timeout: float = 10):
        if not callable(write_gate):
            raise TransportRefused("a write gate is required")
        if credentials is None:
            from trading.alpaca_client import load_credentials        # existing loader: env first, then .env
            credentials = load_credentials()
        key, secret = credentials
        self._headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret, "Accept": "application/json"}
        self.write_gate = write_gate
        self._opener = opener or _default_opener()
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"PaperHttpTransport(host={PAPER_HOST!r}, credentials=<hidden>)"

    def request(self, method: str, path: str, params: dict | None = None, body: dict | None = None):
        check_request(method, path)
        if method != "GET":
            try:
                self.write_gate()
            except Exception as exc:
                raise TransportRefused(f"write refused before sending: {exc}") from None
        url = PAPER_HOST + path + (("?" + urllib.parse.urlencode(params)) if params else "")
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc != _NETLOC:
            raise TransportRefused("URL does not resolve to the paper host")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = dict(self._headers)
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                final = urllib.parse.urlsplit(resp.geturl())
                if final.scheme != "https" or final.netloc != _NETLOC:
                    raise _Redirected("the answer came from a different host")
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as exc:                       # an HTTP answer with an error status
            status, raw = exc.code, exc.read()
        except _Redirected as exc:                                   # sent, but no acceptable answer
            if method != "GET":
                raise TimeoutError(f"{exc}: write outcome UNKNOWN (sent; never resubmitted)") from None
            raise TransportRefused(str(exc)) from None
        except Exception as exc:                                     # no usable answer: outcome unknown
            raise TimeoutError(f"no usable response from the paper host ({type(exc).__name__})") from None
        try:
            return status, (json.loads(raw) if raw else None)
        except ValueError:
            return status, {"message": "non-JSON response"}
