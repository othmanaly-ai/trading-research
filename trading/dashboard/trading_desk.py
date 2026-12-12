"""Trading desk for Live Trading (GET /api/trading-desk). READ-ONLY and display only.

Signals: the same local UT Bot calculation and candle cache as Shadow scanner (external_signals_view._bars / ut_bot),
so both views show the same BUY/SELL on the same candles. Performance, positions, orders and activity come only from
stored records, kept apart by source: LIVE (supervised live runner), PAPER (fractional and multi-asset paper runners),
REPLAY (the synthetic demo ledger). Missing records are reported as missing, never filled in. Never imports broker or
order code, never loads credentials, sends nothing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from trading.dashboard import external_signals_view as xs

ET = ZoneInfo("America/New_York")
SYMBOL = "BTC/USD"
STALE_AFTER_MIN = 15            # three 5-minute candles without a new bar
TERMINAL = {"filled", "cancelled", "canceled", "expired", "rejected", "done_for_day", "replaced"}
PERIODS = ("today", "week", "month", "all")
SOURCES = {
    "LIVE": "LIVE · supervised live runner records (live submission is disabled in this build)",
    "PAPER": "PAPER · Alpaca paper account · mechanics tests, not strategy results",
    "REPLAY": "REPLAY · synthetic demo data, simulated outcomes · not market data, not broker results",
}


def _ts(s) -> datetime | None:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _d(x) -> Decimal | None:
    try:
        return Decimal(str(x)) if x not in (None, "", "None") else None
    except InvalidOperation:
        return None


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def period_start(period: str, now: datetime) -> datetime | None:
    day = now.astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0)
    return {"today": day, "week": day - timedelta(days=day.weekday()), "month": day.replace(day=1)}.get(period)


def _symbol(s: dict) -> str | None:
    return s.get("symbol") or (s.get("session") or {}).get("symbol") or (s.get("limits") or {}).get("symbol")


def _order_time(s: dict, order_id: str | None) -> str | None:
    """When the broker was last seen on this order (the fill), from the session's own timeline."""
    seen = [e["at"] for e in s.get("timeline", []) if e.get("order_id") == order_id]
    return seen[-1] if seen else None


def round_trips(source: str, sessions: list[dict]) -> list[dict]:
    """Closed trades: a filled entry and a filled exit (exit, stop or protection). Long only, as the runners trade."""
    out = []
    for s in sessions:
        if "error" in s:
            continue
        orders = {o.get("role"): o for o in s.get("orders", [])}
        entry = orders.get("entry")
        exit_ = next((orders[r] for r in ("exit", "stop", "protection") if orders.get(r, {}).get("status") == "filled"), None)
        if not entry or entry.get("status") != "filled" or not exit_:
            continue
        qty, px_in, px_out = _d(entry.get("filled_qty")), _d(entry.get("avg_fill_price")), _d(exit_.get("avg_fill_price"))
        if None in (qty, px_in, px_out):
            continue
        closed = _order_time(s, exit_.get("client_order_id")) or s.get("last_event_utc")
        out.append({"source": source, "file": s.get("file"), "symbol": _symbol(s), "label": s.get("mode_label") or s.get("source_label"),
                    "qty": str(qty), "entry_price": str(px_in), "exit_price": str(px_out), "exit_role": exit_.get("role"),
                    "entry_time": _order_time(s, entry.get("client_order_id")), "closed_time": closed,
                    "net": float((px_out - px_in) * qty), "fees": None})   # the runners record no fee on these fills
    return sorted(out, key=lambda t: t["closed_time"] or "")


def stats(trades: list[dict], period: str, now: datetime) -> dict:
    start = period_start(period, now)
    rows = [t for t in trades if start is None or ((_ts(t["closed_time"]) or now) >= start)]
    curve, peak, dd = 0.0, 0.0, 0.0
    for t in rows:
        curve += t["net"]
        peak, dd = max(peak, curve), max(dd, peak - curve)
    wins = sum(t["net"] > 0 for t in rows)
    return {"net": round(sum(t["net"] for t in rows), 6) if rows else None, "closed_trades": len(rows),
            "win_rate": wins / len(rows) if rows else None, "max_drawdown": round(dd, 6) if rows else None,
            "fees": None, "fees_note": "fees not recorded on these fills" if rows else None, "trades": rows[::-1]}


def replay_stats(snapshot: dict | None, period: str) -> dict:
    a = (snapshot or {}).get("account")
    if not a:
        return {"net": None, "closed_trades": 0, "note": "no replay ledger loaded"}
    if period != "all":
        return {"net": None, "closed_trades": None, "note": "the replay ledger keeps totals only, not trade dates: use All"}
    st = snapshot.get("strategies", [])
    n, w = sum(x.get("trades", 0) for x in st), sum(x.get("wins", 0) for x in st)
    return {"net": a.get("realized_pnl"), "closed_trades": n, "win_rate": w / n if n else None,
            "max_drawdown_pct": max((x.get("max_drawdown") or 0) for x in st) if st else None,
            "fees": None, "fees_note": "modeled costs are inside the net; not broken out", "trades": []}


def book(source: str, sessions: list[dict]) -> dict:
    """Positions and working orders from the newest session's broker confirmation; FLAT only when it says so."""
    good = sorted((s for s in sessions if "error" not in s), reverse=True,
                  key=lambda s: s.get("last_event_utc") or (s.get("timeline") or [{}])[-1].get("at") or "")
    if not good:
        return {"source": source, "state": "NO RECORD", "positions": [], "orders": []}
    s = good[0]
    conf = s.get("last_broker_confirmation") or s.get("flat") or s.get("end") or {}
    pos = _d(conf.get("position"))
    working = [o | {"symbol": _symbol(s)} for o in s.get("orders", []) if str(o.get("status", "")).lower() not in TERMINAL]
    stop = next((o for o in s.get("orders", []) if o.get("role") in ("stop", "protection")), None)
    state = ("WORKING ORDER" if working else "IN POSITION" if pos not in (None, Decimal(0)) else
             "FLAT" if pos == Decimal(0) else "UNCONFIRMED")
    entry = next((o for o in s.get("orders", []) if o.get("role") == "entry"), {})
    return {"source": source, "state": state, "as_of": conf.get("at") or s.get("last_event_utc"), "file": s.get("file"),
            "positions": [] if pos in (None, Decimal(0)) else [{
                "symbol": _symbol(s), "side": "long", "qty": str(pos), "fill_price": entry.get("avg_fill_price"),
                "protection": f"{stop['role']} {stop.get('status')}" if stop else "no protective order recorded"}],
            "orders": working}


def signal_well(bars: list[dict], ut: dict, now: datetime) -> dict | None:
    """Readings for the Signal Well: how close the last closed candle is to the UT Bot stop (pressure 1 = touching it,
    so the next candle can flip the signal), how fast the market moves (ATR as a share of price), and how often it flipped."""
    if not ut["stop"] or not ut.get("atr"):
        return None
    t, stop = ut["stop"][-1]["t"], ut["stop"][-1]["stop"]
    close = next(b["c"] for b in bars if b["t"] == t)
    loss = xs.UT_BOT["key_value"] * ut["atr"]
    recent = [s for s in ut["signals"] if (_ts(s["t"]) or now) >= now - timedelta(hours=6)]
    return {"candle": t, "close": close, "stop": stop, "side": "ABOVE STOP" if close > stop else "BELOW STOP",
            "pressure": round(max(0.0, 1 - abs(close - stop) / loss), 3), "atr": float(f"{ut['atr']:.6g}"),
            "atr_pct": round(ut["atr"] / close * 100, 4), "signals_6h": len(recent), "per_hour": round(len(recent) / 6, 2),
            "last_signal": ut["signals"][0] if ut["signals"] else None}


def _sessions() -> dict[str, list[dict]]:
    from trading.dashboard import fractional_view, live_session_view, market_paper_view
    def get(f):
        try:
            return f().get("sessions", [])
        except Exception as exc:                          # shown in the activity log, never hidden
            return [{"file": f.__module__, "error": f"unreadable: {type(exc).__name__}"}]
    return {"LIVE": get(live_session_view.collect),
            "PAPER": get(fractional_view.collect) + get(market_paper_view.collect)}


def collect(now: datetime | None = None, snapshot: dict | None = None, sessions: dict[str, list[dict]] | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    bars, err = xs._bars(now, SYMBOL)
    ut = xs.ut_bot(bars, now, xs.UT_BOT["key_value"], xs.UT_BOT["atr_period"], xs.UT_BOT["warmup_bars"])
    last = _ts(bars[-1]["t"]) if bars else None
    age = (now - last).total_seconds() / 60 if last else None
    fresh = {"status": "STALE" if err or age is None or age > STALE_AFTER_MIN else "FRESH", "error": err,
             "last_candle_open": bars[-1]["t"] if bars else None, "age_min": round(age, 1) if age is not None else None,
             "last_closed_candle": ut["stop"][-1]["t"] if ut["stop"] else None,
             "last_signal": ut["signals"][0]["t"] if ut["signals"] else None}
    well = signal_well(bars, ut, now)
    sessions = _sessions() if sessions is None else sessions
    trades = {src: round_trips(src, sessions.get(src, [])) for src in ("LIVE", "PAPER")}
    # every period at once, so switching Today/Week/Month/All in the page is instant and the figures stay steady
    perf = {src: {"label": SOURCES[src], "periods": {p: stats(trades[src], p, now) for p in PERIODS}} for src in ("LIVE", "PAPER")}
    perf["REPLAY"] = {"label": SOURCES["REPLAY"], "periods": {p: replay_stats(snapshot, p) for p in PERIODS}}

    # decisions and fills recorded on this chart's symbol, matched to the candle that contains them
    def candle(t: str | None) -> str | None:
        ts = _ts(t)
        return _iso(ts.replace(minute=ts.minute - ts.minute % 5, second=0, microsecond=0)) if ts else None
    on_chart = lambda s: (_symbol(s) or "").replace("/", "").upper() == SYMBOL.replace("/", "")   # noqa: E731
    decisions = {}
    fills = []
    for src, ss in sessions.items():
        for s in ss:
            if "error" in s or not on_chart(s):
                continue
            for e in s.get("timeline", []):
                if e.get("kind") == "decision":
                    decisions[candle(e["at"])] = {"source": src, "detail": e.get("detail"), "at": e["at"]}
            for o in s.get("orders", []):
                if o.get("status") == "filled":
                    fills.append({"source": src, "role": o.get("role"), "price": o.get("avg_fill_price"), "qty": o.get("filled_qty"),
                                  "candle": candle(_order_time(s, o.get("client_order_id")))})
    feed = [u | {"source": "UT Bot · Local", "decision": decisions.get(u["t"])} for u in ut["signals"][:50]]

    activity = [{"at": u["t"], "kind": "signal", "source": "UT Bot · Local", "text": f"UT {u['signal']} {SYMBOL} close {u['close']:,.2f} stop {u['stop']:,.2f}",
                 "record": u} for u in ut["signals"][:50]]
    if err:
        activity.append({"at": _iso(now), "kind": "error", "source": "candles", "text": err, "record": {"error": err}})
    for src, ss in sessions.items():
        for s in ss:
            if "error" in s:
                activity.append({"at": _iso(now), "kind": "error", "source": src, "text": f"{s.get('file')}: {s['error']}", "record": s})
                continue
            for e in s.get("timeline", []):
                kind = "decision" if e.get("kind") == "decision" else "error" if "error" in str(e.get("kind")) else "order"
                activity.append({"at": e["at"], "kind": kind, "source": f"{src} · {_symbol(s)}",
                                 "text": f"{e.get('kind')}{' · ' + e['detail'] if e.get('detail') else ''}",
                                 "record": e | {"file": s.get("file"), "session_label": s.get("mode_label") or s.get("source_label")}})
            for a in s.get("alerts", []):
                activity.append({"at": a.get("at") or s.get("last_event_utc"), "kind": "error", "source": src, "text": str(a), "record": a})
    activity.sort(key=lambda a: a["at"] or "", reverse=True)

    return {"label": "TRADING DESK · read-only · display only · order submission disabled", "order_submission": False,
            "periods": PERIODS, "symbol": SYMBOL, "signal_source": "UT Bot · Local",
            "ut_settings": {k: xs.UT_BOT[k] for k in ("key_value", "atr_period", "warmup_bars")},
            "freshness": fresh, "well": well, "bars": bars, "stop": ut["stop"], "signals": feed, "fills": fills,
            "performance": perf, "books": [book(src, sessions.get(src, [])) for src in ("LIVE", "PAPER")],
            "activity": activity[:200], "checked_utc": _iso(now)}
