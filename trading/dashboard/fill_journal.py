"""Fill Quality Journal: what each order was expected to do, what the ledger recorded, where time or price was lost.

Read-only. Built on the execution-lab ledger (`ledger.derive` for states, fills, duplicates and protection); it sends
nothing, changes no order path and imports no broker code. Two clearly separated sources:
- SYNTHETIC: a built-in example session with synthetic quotes (in-memory ledger, never a paper or live order).
- PAPER: the supervised session ledgers, read through `paper_readiness` (opened read-only).

Price difference = execution cost per share against the last valid quote midpoint recorded at or before the first
submission: buy = avg fill - mid, sell = mid - avg fill, so positive always means cost. Anything not measurable is
"Unmeasured" with its reason, never a zero.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from trading.execution_lab import ledger as L
from trading.execution_lab import quantity as Q

SYNTHETIC_LABEL = ("SYNTHETIC · example session with synthetic quotes, prices and clock · in-memory ledger · "
                   "never a paper or live order · not evidence of execution quality")
PAPER_QUOTES_MISSING = ("no quote record on disk: the paper session runner keeps its quotes only in its printed "
                        "report, not beside the ledger")
STOP_NOTE = "protective stop: it is priced at trigger, not at submission, so a submission midpoint does not apply"
EVENT_LABEL = {"submit_requested": "submit attempt", "submit_outcome_unknown": "submit outcome unknown",
               "broker_ack": "acknowledged", "broker_reject": "rejected", "cancel_requested": "cancel requested",
               "broker_cancelled": "cancelled", "cancel_rejected": "cancel rejected", "leg_active": "leg active",
               "leg_held": "leg held"}


def _ts(s) -> datetime | None:
    """ISO text -> aware UTC datetime; None when missing or unreadable. Nanoseconds are cut to microseconds."""
    if not isinstance(s, str) or not s:
        return None
    s = s.replace("Z", "+00:00")
    if "." in s:                                     # 14:30:00.123456789+00:00 -> 14:30:00.123456+00:00
        head, rest = s.split(".", 1)
        digits = "".join(c for c in rest if c.isdigit())
        s = f"{head}.{digits[:6]}{rest[len(digits):]}"
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d.astimezone(timezone.utc) if d.tzinfo else None


def _secs(a, b) -> float | None:
    da, db = _ts(a), _ts(b)
    return None if da is None or db is None else round((db - da).total_seconds(), 3)


def _valid_quote(q: dict) -> bool:
    try:
        bid, ask = float(q["bid"]), float(q["ask"])
    except (KeyError, TypeError, ValueError):
        return False
    return 0 < bid <= ask and _ts(q.get("t")) is not None


def _quote_at(quotes: list[dict], symbol: str, at: str) -> dict | None:
    """Last valid quote for `symbol` whose own timestamp is at or before `at`."""
    t = _ts(at)
    ok = [q for q in quotes if q.get("symbol") == symbol and _valid_quote(q) and _ts(q["t"]) <= t]
    return max(ok, key=lambda q: _ts(q["t"])) if ok else None


def _quality(o: L.OrderView, submit_at: str | None, quotes: list[dict] | None, missing_quotes: str) -> dict:
    out = {"side": o.side, "filled_qty": Q.text(o.filled_qty), "avg_fill_price": o.avg_fill_price,
           "submitted_utc": submit_at, "quote": None, "quote_age_s": None, "mid": None,
           "diff_per_share": None, "diff_bp": None, "diff_total": None, "status": "UNMEASURED", "reason": None}
    if not o.filled_qty:
        out["reason"] = "no fill recorded"
    elif o.purpose == "protect":
        out["reason"] = STOP_NOTE
    elif submit_at is None or _ts(submit_at) is None:
        out["reason"] = "no submission timestamp recorded"
    elif quotes is None:
        out["reason"] = missing_quotes
    elif (q := _quote_at(quotes, o.symbol, submit_at)) is None:
        out["reason"] = f"no valid {o.symbol} quote recorded at or before submission"
    else:
        mid = (float(q["bid"]) + float(q["ask"])) / 2
        diff = (o.avg_fill_price - mid) if o.side == "buy" else (mid - o.avg_fill_price)
        out |= {"quote": q, "mid": round(mid, 6), "quote_age_s": _secs(q["t"], submit_at),
                "diff_per_share": round(diff, 6), "diff_bp": round(diff / mid * 1e4, 3),
                "diff_total": round(diff * float(o.filled_qty), 4), "status": "MEASURED"}
    return out


def journal(events: list[dict], duplicates: list[dict] | None = None, quotes: list[dict] | None = None,
            missing_quotes: str = PAPER_QUOTES_MISSING) -> dict:
    """One session: per-order timeline and fill quality, plus the session summary. `quotes=None` means no quote
    source exists for the session (every price difference is Unmeasured with `missing_quotes` as the reason)."""
    d = L.derive(events, 0.0)
    orders, intents = d["orders"], {e["order_id"]: e["payload"] for e in events if e["kind"] == "intent_created"}
    by_id = {e["event_id"]: e for e in events}
    last_utc = events[-1]["ts_utc"] if events else None
    rows = []
    for oid, o in orders.items():
        mine = [e for e in events if e["order_id"] == oid]
        submits = [e for e in mine if e["kind"] == "submit_requested"]
        submit_at = submits[0]["ts_utc"] if submits else None
        ignored = {s for s, _, _ in o.ignored}
        tl, done = [], Decimal(0)
        for e in mine:
            k, p = e["kind"], e["payload"]
            if k == "fill":
                if e["seq"] in ignored:
                    label, flag = f"fill {p.get('exec_id')} repeated · ignored (already applied)", "duplicate"
                else:
                    done += Q.qty(p["qty"], "fill qty")
                    label = f"{'final' if done >= o.qty else 'partial'} fill {p.get('qty')} @ {p.get('price')}"
                    flag = None
                tl.append({"at_utc": e["ts_utc"], "seq": e["seq"], "event": label, "flag": flag})
            elif k in EVENT_LABEL:
                extra = f" · {p['reason']}" if k == "broker_reject" and p.get("reason") else ""
                tl.append({"at_utc": e["ts_utc"], "seq": e["seq"], "event": EVENT_LABEL[k] + extra, "flag": None})
        for x in duplicates or []:                      # repeats the ledger refused to store: shown, never applied
            orig = by_id.get(x["event_id"])
            if orig and orig["order_id"] == oid:
                tl.append({"at_utc": x["ts_utc"], "seq": None, "event": f"{x['event_id']} delivered again · "
                           "kept in the duplicates table, not applied", "flag": "duplicate"})
        q = _quality(o, submit_at, quotes, missing_quotes)
        if q["quote"]:
            tl.append({"at_utc": q["quote"]["t"], "seq": None, "flag": "quote",
                       "event": f"quote used · bid {q['quote']['bid']} / ask {q['quote']['ask']} · mid {q['mid']}"})
        gap = None
        fills = [e for e in mine if e["kind"] == "fill" and e["seq"] not in ignored]
        if o.purpose == "entry" and fills:
            kids = {k for k, p in intents.items() if p.get("parent") == oid}
            acks = [e for e in events if e["order_id"] in kids and e["kind"] in ("broker_ack", "leg_active")]
            first = fills[0]["ts_utc"]
            if acks:
                tl.append({"at_utc": acks[0]["ts_utc"], "seq": acks[0]["seq"], "flag": "protection",
                           "event": f"protective stop acknowledged ({acks[0]['order_id'].split(':')[-1]})"})
                gap = {"from_utc": first, "to_utc": acks[0]["ts_utc"], "seconds": _secs(first, acks[0]["ts_utc"]),
                       "open": False}
            else:
                gap = {"from_utc": first, "to_utc": last_utc, "seconds": _secs(first, last_utc), "open": True}
        tl.sort(key=lambda r: (_ts(r["at_utc"]) or datetime.max.replace(tzinfo=timezone.utc), r["seq"] or 0))
        prev = None
        for r in tl:
            r["elapsed_s"] = _secs(prev, r["at_utc"]) if prev else None
            prev = r["at_utc"]
            if gap and not gap["open"] and gap["from_utc"] <= r["at_utc"] <= gap["to_utc"] and r["flag"] != "quote":
                r["unprotected"] = True
        p = intents.get(oid, {})
        rows.append({"order_id": oid, "symbol": o.symbol, "side": o.side, "purpose": o.purpose, "qty": Q.text(o.qty),
                     "expected": _expected(p), "state": o.state, "state_label": L.LABEL.get(o.state, o.state),
                     "submit_attempts": o.submit_attempts, "timeline": tl, "quality": q,
                     "unprotected_after_fill": gap, "anomalies": o.anomalies})
    return {"orders": rows, "summary": _summary(orders, rows, d, last_utc), "events": len(events),
            "duplicates": len(duplicates or []), "quotes": None if quotes is None else len(quotes),
            "quotes_note": missing_quotes if quotes is None else None}


def _expected(p: dict) -> str:
    s = p.get("spec") or {}
    price = (f"limit {s['limit_price']}" if s.get("limit_price") is not None else
             f"stop {s['stop_price']}" if s.get("stop_price") is not None else s.get("type", "?"))
    return f"{p.get('purpose', '?')} {p.get('side', '?')} {p.get('qty', '?')} {p.get('symbol', '?')} · {price}"


def _summary(orders: dict, rows: list[dict], d: dict, last_utc: str | None) -> dict:
    sent = [o for o in orders.values() if o.submit_attempts]
    priced = [o for o in sent if o.purpose in ("entry", "exit")]          # protective stops are meant not to fill
    want, got = sum((o.qty for o in priced), Decimal(0)), sum((o.filled_qty for o in priced), Decimal(0))
    measured = [r for r in rows if r["quality"]["status"] == "MEASURED"]
    filled = [r for r in rows if Decimal(r["quality"]["filled_qty"]) > 0]
    worst = max(measured, key=lambda r: r["quality"]["diff_bp"], default=None)
    gaps = [{"symbol": g["symbol"], "from_utc": g["from_utc"], "to_utc": g["to_utc"],
             "seconds": _secs(g["from_utc"], g["to_utc"]), "open": False} for g in d["unprotected_intervals"]]
    gaps += [{"symbol": p["symbol"], "from_utc": p["unprotected_since"], "to_utc": last_utc,
              "seconds": _secs(p["unprotected_since"], last_utc), "open": True}
             for p in d["protection"] if p["unprotected_since"]]
    longest = max((g for g in gaps if g["seconds"] is not None), key=lambda g: g["seconds"], default=None)
    return {
        "fill_rate_qty": {"value": float(got / want) if want else None, "filled": Q.text(got), "ordered": Q.text(want),
                          "n": len(priced), "basis": "filled ÷ ordered shares over submitted entry and exit orders"},
        "orders_filled": {"value": sum(o.state == L.FILLED for o in priced), "n": len(priced),
                          "basis": "entry and exit orders completely filled"},
        "rejected": {"value": sum(o.state == L.REJECTED for o in sent), "n": len(sent), "basis": "submitted orders"},
        "cancelled": {"value": sum(o.state == L.CANCELLED for o in sent), "n": len(sent), "basis": "submitted orders"},
        "worst_price_difference": {"value": worst and worst["quality"]["diff_bp"],
                                   "per_share": worst and worst["quality"]["diff_per_share"],
                                   "order_id": worst and worst["order_id"], "n": len(measured), "of": len(filled),
                                   "basis": "measured fills (positive = cost); the rest are Unmeasured"},
        "longest_unprotected": {"value": longest and longest["seconds"], "interval": longest, "n": len(gaps),
                                "basis": "recorded intervals with a position not covered by an acknowledged stop"},
    }


# ---------------------------------------------------------------- the built-in SYNTHETIC session

def synthetic_session() -> tuple[list[dict], list[dict], list[dict]]:
    """A labelled synthetic session through a real in-memory ledger: a partial then final fill, a repeated fill
    delivery, a protective stop acknowledged 15 s after the first fill, a fill with no quote, a rejected order, a
    cancelled order and an exit. Symbols SYN and SYNB are fictional."""
    led, n = L.Ledger(), [0]

    def at(hms):
        return f"2030-06-03T{hms}+00:00"

    def ev(hms, kind, oid, eid=None, src="local", **p):
        n[0] += 1
        led.append(eid or f"{kind}:{oid}:{n[0]}", at(hms), kind, src, p, oid, "synthetic-fill-journal")

    def order(hms, oid, symbol, side, qty, purpose, price, parent=None):
        spec = {"type": "stop", "stop_price": price} if purpose == "protect" else {"type": "limit", "limit_price": price}
        ev(hms, "intent_created", oid, symbol=symbol, side=side, qty=qty, ref_price=price, purpose=purpose,
           spec=spec | {"time_in_force": "day"}, **({"parent": parent} if parent else {}))
        ev(hms, "validated", oid)
        ev(hms, "submit_requested", oid, qty=qty, side=side, symbol=symbol)

    def fill(hms, oid, exec_id, qty, price):
        ev(hms, "fill", oid, eid=f"fill:{exec_id}", src="broker", exec_id=exec_id, qty=qty, price=price)

    order("14:30:02", "E1", "SYN", "buy", 100, "entry", 100.10)
    ev("14:30:03", "broker_ack", "E1", src="broker")
    fill("14:30:04", "E1", "F1", 40, 100.05)
    fill("14:30:06", "E1", "F2", 60, 100.08)
    order("14:30:07", "E1:stop", "SYN", "sell", 100, "protect", 99.50, parent="E1")
    fill("14:30:09", "E1", "F2", 60, 100.08)                          # same execution delivered again
    ev("14:30:19", "broker_ack", "E1:stop", src="broker")              # protection confirmed 15 s after the first fill
    order("14:45:00", "E2", "SYN", "buy", 50, "entry", 99.80)
    ev("14:45:01", "broker_reject", "E2", src="broker", reason="synthetic: exceeds the position limit")
    order("15:10:00", "E3", "SYNB", "buy", 20, "entry", 50.05)          # SYNB has no quotes recorded
    ev("15:10:01", "broker_ack", "E3", src="broker")
    fill("15:10:02", "E3", "F3", 20, 50.04)
    order("15:10:02", "E3:stop", "SYNB", "sell", 20, "protect", 49.50, parent="E3")
    ev("15:10:03", "broker_ack", "E3:stop", src="broker")
    order("15:20:00", "E4", "SYN", "buy", 30, "entry", 99.70)
    ev("15:20:01", "broker_ack", "E4", src="broker")
    ev("15:25:00", "cancel_requested", "E4")
    ev("15:25:01", "broker_cancelled", "E4", src="broker")
    for oid in ("E1:stop", "E3:stop"):                                 # stops withdrawn before the exits
        ev("15:55:00", "cancel_requested", oid)
        ev("15:55:01", "broker_cancelled", oid, src="broker")
    order("15:55:02", "X1", "SYN", "sell", 100, "exit", 100.20)
    ev("15:55:03", "broker_ack", "X1", src="broker")
    fill("15:55:04", "X1", "F4", 100, 100.21)
    order("15:55:02", "X3", "SYNB", "sell", 20, "exit", 50.10)
    ev("15:55:03", "broker_ack", "X3", src="broker")
    fill("15:55:05", "X3", "F5", 20, 50.11)
    events, dups = led.events(), led.duplicates()
    led.close()
    quotes = [{"symbol": "SYN", "t": at("14:29:58"), "bid": 99.98, "ask": 100.02},
              {"symbol": "SYN", "t": at("14:30:00"), "bid": 100.00, "ask": 100.04},
              {"symbol": "SYN", "t": at("14:30:05"), "bid": 100.04, "ask": 100.08},     # after submission: not used
              {"symbol": "SYN", "t": at("14:44:58"), "bid": 99.84, "ask": 99.88},
              {"symbol": "SYN", "t": at("15:19:59"), "bid": 99.74, "ask": 99.78},
              {"symbol": "SYN", "t": at("15:55:01"), "bid": 100.22, "ask": 100.26}]
    return events, dups, quotes


def synthetic() -> dict:
    events, dups, quotes = synthetic_session()
    return {"label": SYNTHETIC_LABEL, "session": "synthetic example", **journal(events, dups, quotes)}
