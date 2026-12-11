"""TradingView webhook receiver for BullishAlgo alerts (display only; no broker or order code).

  python -m trading.external_signals serve                 # 127.0.0.1:8766; HTTPS comes from a tunnel in front of it
  python -m trading.external_signals webhook-url [BASE]    # prints the Webhook URL for TradingView (owner's window only)
  python -m trading.external_signals send-test BUY|SELL|duplicate|invalid   # TEST alerts saved to the store, kept out of the real history

Routes: POST /tv/<webhook token> saves one alert; GET /alerts needs "Authorization: Bearer <read token>"; GET /health.
Tokens live in data/external_signals/receiver.json (git-ignored), created on first start.
"""

from __future__ import annotations

import argparse
import hmac
import json
import secrets
import sys
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from trading.external_signals import core

PORT = 8766


def load_config(path: Path = core.CONFIG, port: int = PORT) -> dict:
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"url": f"http://127.0.0.1:{port}", "webhook_token": secrets.token_urlsafe(24),
                                    "read_token": secrets.token_urlsafe(24)}, indent=2), encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


def make_server(port: int, cfg: dict, con) -> ThreadingHTTPServer:
    hook = f"/tv/{cfg['webhook_token']}"

    class H(BaseHTTPRequestHandler):
        def _send(self, payload: dict, status: int = 200):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):            # never log the request line: it carries the webhook token
            pass

        def do_POST(self):
            if not hmac.compare_digest(self.path.encode(), hook.encode()):
                return self._send({"error": "not found"}, 404)
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > core.MAX_BODY:
                return self._send({"error": f"body must be 1..{core.MAX_BODY} bytes"}, 413)
            res = core.store(con, self.rfile.read(n))
            print(f"{core.now_utc()} alert #{res['id']} {'VALID' if res['valid'] else 'INVALID: ' + res['error']}"
                  f"{' (repeat delivery, stored once)' if res['duplicate'] else ''}", flush=True)
            return self._send(res, 200 if res["valid"] else 422)

        def do_GET(self):
            if self.path == "/health":
                return self._send({"ok": True, "receiver": "external_signals", "time_utc": core.now_utc()})
            if self.path.split("?")[0] == "/alerts":
                given = self.headers.get("Authorization", "")
                if not hmac.compare_digest(given.encode(), f"Bearer {cfg['read_token']}".encode()):
                    return self._send({"error": "unauthorized"}, 401)
                return self._send({"receiver_time_utc": core.now_utc(), "alerts": core.rows(con)})
            return self._send({"error": "not found"}, 404)

    return ThreadingHTTPServer(("127.0.0.1", port), H)


def send_test(kind: str) -> int:
    """TEST alerts on the last closed 5-minute BTC/USD candle, marked test=true so they never join the real history.
    Saved straight into the store (no HTTP write from trading/); the HTTP path is covered by tests/test_external_signals.py."""
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    bar = now - timedelta(minutes=now.minute % 5 + 5)              # the last closed 5-minute candle
    msg = core.TEMPLATE | {"symbol": "BTCUSD", "exchange": "TEST", "timeframe": "5", "bar_time": bar.isoformat(),
                           "alert_time": core.now_utc(), "price": "", "test": True}
    if kind == "SELL":
        msg["signal"] = "SELL"
    if kind == "invalid":
        msg = {"source": core.SOURCE, "test": True, "note": "TEST message with no BUY/SELL signal"}
    body = json.dumps(msg).encode()
    con = core.connect()
    for _ in range(2 if kind == "duplicate" else 1):
        print(f"{kind}: {core.store(con, body)}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=PORT)
    w = sub.add_parser("webhook-url")
    w.add_argument("base", nargs="?", default=None, help="public HTTPS base, e.g. https://<tunnel host>")
    t = sub.add_parser("send-test")
    t.add_argument("kind", choices=["BUY", "SELL", "duplicate", "invalid"])
    a = ap.parse_args(argv)
    cfg = load_config()
    if a.cmd == "serve":
        con = core.connect()
        httpd = make_server(a.port, cfg, con)
        print(f"External signals receiver on http://127.0.0.1:{a.port} (display only, no orders). Store: {core.DB}. Ctrl+C to stop.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    if a.cmd == "webhook-url":
        print(f"{(a.base or cfg['url']).rstrip('/')}/tv/{cfg['webhook_token']}")
        return 0
    return send_test(a.kind)


if __name__ == "__main__":
    sys.exit(main())
