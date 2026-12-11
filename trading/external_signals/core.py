"""Parse and store TradingView alerts. Pure stdlib; no broker or order code (display only).

Expected message (pasted into the Message box of each BullishAlgo alert; TradingView fills the {{...}} fields):
  {"source":"BullishAlgo","signal":"BUY","symbol":"{{ticker}}","exchange":"{{exchange}}","timeframe":"{{interval}}",
   "bar_time":"{{time}}","alert_time":"{{timenow}}","price":"{{close}}"}
Anything else is saved with its original text and marked INVALID, never shown as a BullishAlgo signal.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "data" / "external_signals"          # git-ignored
DB = FOLDER / "signals.sqlite"
CONFIG = FOLDER / "receiver.json"                     # tokens; never committed, never printed in chat
SOURCE = "BullishAlgo"
MAX_BODY = 8192

TEMPLATE = {"source": SOURCE, "signal": "BUY", "symbol": "{{ticker}}", "exchange": "{{exchange}}",
            "timeframe": "{{interval}}", "bar_time": "{{time}}", "alert_time": "{{timenow}}", "price": "{{close}}"}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _iso(value) -> str | None:
    try:
        t = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:                              # TradingView's {{time}}/{{timenow}} are UTC
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse(body: bytes) -> dict:
    """One message -> {"valid": True, fields...} or {"valid": False, "error": why it does not identify a signal}."""
    test = False                                      # set below; keeps the TEST label on rejected test messages

    def bad(why: str) -> dict:
        return {"valid": False, "error": why, "is_test": test}
    try:
        m = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return bad("not JSON: the alert message must be the BullishAlgo JSON template")
    if not isinstance(m, dict):
        return bad("not a JSON object")
    test = m.get("test") is True
    unfilled = sorted(k for k, v in m.items() if isinstance(v, str) and "{{" in v)
    if unfilled:
        return bad(f"TradingView left placeholders unfilled: {', '.join(unfilled)}")
    if str(m.get("source", "")).strip().lower() != SOURCE.lower():
        return bad(f'does not identify the signal: "source" must be "{SOURCE}" (generic or other alerts are not BullishAlgo signals)')
    signal = str(m.get("signal", "")).strip().upper()
    if signal not in ("BUY", "SELL"):
        return bad('does not identify the signal: "signal" must be BUY or SELL')
    missing = [k for k in ("symbol", "exchange", "timeframe", "alert_time") if not str(m.get(k, "")).strip()]
    if missing:
        return bad(f"missing {', '.join(missing)}")
    alert_time = _iso(m["alert_time"])
    bar_time = _iso(m["bar_time"]) if str(m.get("bar_time", "")).strip() else None
    if alert_time is None or (m.get("bar_time") and bar_time is None):
        return bad("alert_time or bar_time is not a timestamp")
    price = None
    if str(m.get("price", "")).strip():
        try:
            price = float(m["price"])
        except (TypeError, ValueError):
            return bad("price is not a number")
    return {"valid": True, "source": SOURCE, "signal": signal, "symbol": str(m["symbol"]).strip(),
            "exchange": str(m["exchange"]).strip(), "timeframe": str(m["timeframe"]).strip(), "bar_time_utc": bar_time,
            "alert_time_utc": alert_time, "price": price, "is_test": test}


SCHEMA = """CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, dedupe_key TEXT UNIQUE NOT NULL, received_utc TEXT NOT NULL, last_received_utc TEXT NOT NULL,
  deliveries INTEGER NOT NULL DEFAULT 1, raw TEXT NOT NULL, valid INTEGER NOT NULL, is_test INTEGER NOT NULL, error TEXT,
  source TEXT, signal TEXT, symbol TEXT, exchange TEXT, timeframe TEXT, bar_time_utc TEXT, alert_time_utc TEXT, price REAL)"""
COLS = ("id", "received_utc", "last_received_utc", "deliveries", "raw", "valid", "is_test", "error", "source", "signal",
        "symbol", "exchange", "timeframe", "bar_time_utc", "alert_time_utc", "price")


def connect(db: Path = DB) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(SCHEMA)
    return con


def store(con: sqlite3.Connection, body: bytes, received_utc: str | None = None) -> dict:
    """Save one delivery. A repeat of the same alert (same signal, chart, bar) is stored once; its delivery count rises."""
    raw = body.decode("utf-8", "replace")
    p = parse(body)
    received_utc = received_utc or now_utc()
    if p["valid"]:
        ident = [p[k] for k in ("signal", "exchange", "symbol", "timeframe")] + [p["bar_time_utc"] or p["alert_time_utc"], p["is_test"]]
        key = "alert:" + hashlib.sha256(json.dumps(ident).encode()).hexdigest()
    else:
        key = "raw:" + hashlib.sha256(body).hexdigest()
    with con:
        con.execute(
            "INSERT INTO alerts(dedupe_key, received_utc, last_received_utc, raw, valid, is_test, error, source, signal, symbol,"
            " exchange, timeframe, bar_time_utc, alert_time_utc, price) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(dedupe_key) DO UPDATE SET deliveries = deliveries + 1, last_received_utc = excluded.received_utc",
            (key, received_utc, received_utc, raw, int(p["valid"]), int(p.get("is_test", False)), p.get("error"), p.get("source"),
             p.get("signal"), p.get("symbol"), p.get("exchange"), p.get("timeframe"), p.get("bar_time_utc"),
             p.get("alert_time_utc"), p.get("price")))
        row = con.execute("SELECT id, deliveries FROM alerts WHERE dedupe_key = ?", (key,)).fetchone()
    return {"id": row[0], "duplicate": row[1] > 1, "deliveries": row[1], "valid": p["valid"], "error": p.get("error")}


def rows(con: sqlite3.Connection, limit: int = 500) -> list[dict]:
    out = con.execute(f"SELECT {', '.join(COLS)} FROM alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(zip(COLS, r)) | {"valid": bool(r[5]), "is_test": bool(r[6])} for r in out]
