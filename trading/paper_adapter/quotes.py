"""Quote evidence for price-dependent paper writes (the quote-freshness blocking issue of 2026-11-12). Pure functions.

Owner choice recorded in docs/PAPER_TEST_DECISION_SHEET.md: `max_quote_age_seconds` = 5. The VALUE comes from the
runner's settings and must equal the written authorization (session.py); nothing here holds a default.

Rules (any failure refuses the step; nothing is sent):
- **Newest available quote:** read from Alpaca's latest-quote endpoint (GET /v2/stocks/{symbol}/quotes/latest), which
  returns exactly one quote, the newest. The earlier helper took the last record of one oldest-first page of the past
  minute, which is not the newest when a minute has more quotes than one page.
- **Complete:** timestamp `t`, bid price `bp`, ask price `ap`, bid size `bs` and ask size `as` all present and numeric;
  prices and sizes positive. A missing side (size 0) is incomplete.
- **Ordered:** bid strictly below ask. A locked (bid = ask) or crossed (bid > ask) quote is refused.
- **Timestamp:** RFC 3339 with a time zone. Not in the future and not older than the maximum, both measured on the
  BROKER's clock: local UTC time plus the offset measured from GET /v2/clock (`ClockOffset`). An unmeasured offset
  refuses every price-dependent write (fail closed).
- **Rechecked at the write:** the quote that priced an order is validated again immediately before that order is sent
  (session write gate), so time spent between pricing and sending counts against the maximum age.

What it does not establish: the quote is IEX only (one exchange), not the consolidated best quote. How Alpaca's paper
simulator fills against it is unverified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

_FRACTION = re.compile(r"^(.*T\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
FUTURE_REASON = "QUOTE FROM THE FUTURE"


@dataclass(frozen=True)
class Quote:
    symbol: str
    t: datetime          # UTC
    bid: float
    ask: float
    bid_size: float
    ask_size: float
    raw_t: str

    def as_dict(self) -> dict:
        return {"symbol": self.symbol, "t": self.raw_t, "bid": self.bid, "ask": self.ask, "bid_size": self.bid_size,
                "ask_size": self.ask_size}


def parse_time(s) -> datetime:
    """RFC 3339 with a time zone (Alpaca sends nanoseconds; precision beyond microseconds is truncated)."""
    if not isinstance(s, str):
        raise ValueError("timestamp missing")
    m = _FRACTION.match(s.strip())
    if not m:
        raise ValueError(f"timestamp {s!r} is not RFC 3339 with a time zone")
    frac = (m[2] or "")[:7]
    d = datetime.fromisoformat(m[1] + frac + ("+00:00" if m[3] == "Z" else m[3]))
    return d.astimezone(timezone.utc)


def _num(x) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x)


def parse(symbol: str, raw) -> tuple[Quote | None, list[str]]:
    """(quote, reasons) from one latest-quote record {"t","bp","ap","bs","as",...}. Structure only; age is in check()."""
    if not isinstance(raw, dict):
        return None, ["QUOTE MISSING: no quote record"]
    r = []
    try:
        t = parse_time(raw.get("t"))
    except ValueError as exc:
        t = None
        r.append(f"QUOTE TIMESTAMP INVALID: {exc}")
    vals = {k: _num(raw.get(k)) for k in ("bp", "ap", "bs", "as")}
    for k, name in (("bp", "bid price"), ("ap", "ask price"), ("bs", "bid size"), ("as", "ask size")):
        if vals[k] is None:
            r.append(f"QUOTE INCOMPLETE: {name} missing or not a number")
        elif not vals[k] > 0:
            r.append(f"QUOTE INCOMPLETE: {name} is {vals[k]} (must be positive)")
    if vals["bp"] and vals["ap"] and vals["bp"] > 0 and vals["ap"] > 0 and not vals["bp"] < vals["ap"]:
        r.append(f"QUOTE {'LOCKED' if vals['bp'] == vals['ap'] else 'CROSSED'}: bid {vals['bp']} is not below ask "
                 f"{vals['ap']}")
    if r:
        return None, r
    return Quote(symbol, t, vals["bp"], vals["ap"], vals["bs"], vals["as"], raw["t"]), []


class ClockOffset:
    """Broker clock minus local clock, measured from GET /v2/clock (timestamp) around a local before/after reading."""

    def __init__(self):
        self.offset_s: float | None = None
        self.evidence = "not measured"

    def measure(self, transport, local_now) -> list[str]:
        before = local_now()
        try:
            st, js = transport.request("GET", "/v2/clock")
        except Exception as exc:
            self.offset_s, self.evidence = None, f"unmeasured ({type(exc).__name__})"
            return [f"BROKER CLOCK UNAVAILABLE ({type(exc).__name__}): quote age cannot be measured"]
        after = local_now()
        try:
            if st != 200 or not isinstance(js, dict):
                raise ValueError(f"HTTP {st}")
            broker = parse_time(js.get("timestamp"))
        except ValueError as exc:
            self.offset_s, self.evidence = None, f"unmeasured ({exc})"
            return [f"BROKER CLOCK UNREADABLE ({exc}): quote age cannot be measured"]
        mid = before + (after - before) / 2
        self.offset_s = (broker - mid).total_seconds()
        self.evidence = (f"broker clock {js.get('timestamp')} vs local midpoint {mid.isoformat()}: offset "
                         f"{self.offset_s:+.3f} s (round trip {(after - before).total_seconds():.3f} s)")
        return []

    def broker_now(self, local_now: datetime) -> datetime | None:
        return None if self.offset_s is None else local_now + timedelta(seconds=self.offset_s)


def check(q: Quote | None, symbol: str, broker_now: datetime | None, max_age_s) -> list[str]:
    """Reasons this quote may NOT price an order at broker time broker_now (empty = it may)."""
    if q is None:
        return ["QUOTE MISSING: nothing priced"]
    if isinstance(max_age_s, bool) or not isinstance(max_age_s, (int, float)) or not max_age_s > 0:
        return [f"MAXIMUM QUOTE AGE UNSET OR INVALID ({max_age_s!r}): price-dependent writes blocked"]
    if broker_now is None:
        return ["BROKER CLOCK OFFSET NOT MEASURED: quote age unknown; price-dependent writes blocked"]
    if q.symbol != symbol:
        return [f"QUOTE FOR THE WRONG SYMBOL: {q.symbol} (order is for {symbol})"]
    age = (broker_now - q.t).total_seconds()
    if age < 0:
        return [f"{FUTURE_REASON}: stamped {q.raw_t}, {-age:.3f} s after the broker-clock time now"]
    if age > max_age_s:
        return [f"QUOTE STALE: {age:.3f} s old > maximum {max_age_s} s (stamped {q.raw_t})"]
    return []


_SYMBOL = re.compile(r"^[A-Z][A-Z.]{0,9}$")
LATEST_PATH = "/v2/stocks/{symbol}/quotes/latest"


def fetch_latest(client, symbol: str, feed: str) -> dict:
    """GET the newest quote through the existing read-only client's host-allowlisted GET (data host only).

    Kept here, not as a new client method: `trading/alpaca_client.py` is part of the frozen dry-run fingerprint and is
    not changed. The symbol and feed are checked before anything is requested; the feed is always explicit."""
    if not isinstance(symbol, str) or not _SYMBOL.match(symbol):
        raise ValueError(f"symbol {symbol!r} refused")
    if feed not in ("iex", "sip"):
        raise ValueError(f"feed {feed!r} refused: request a feed explicitly (iex or sip)")
    from trading.alpaca_client import DATA_URL
    return client._get(DATA_URL, LATEST_PATH.format(symbol=symbol), {"feed": feed})


def latest_from_response(symbol: str, body) -> dict | None:
    """The quote record of a latest-quote response {"symbol": ..., "quote": {...}} (None when absent or for another
    symbol)."""
    if not isinstance(body, dict) or body.get("symbol") not in (None, symbol):
        return None
    q = body.get("quote")
    return q if isinstance(q, dict) else None
