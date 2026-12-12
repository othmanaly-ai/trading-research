"""Trading desk (GET /api/trading-desk). SYNTHETIC sessions and candles only; no network, no broker."""

from datetime import datetime, timedelta, timezone

from trading.dashboard import external_signals_view as xs
from trading.dashboard import trading_desk as desk

T0 = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
iso = lambda t: t.isoformat().replace("+00:00", "Z")                     # noqa: E731


def bars(closes, start=T0):
    return [{"t": iso(start + timedelta(minutes=5 * i)), "o": c, "h": c + 0.5, "l": c - 0.5, "c": c} for i, c in enumerate(closes)]


CLOSES = [100.0] * 40 + [90.0] * 10 + [110.0] * 10                       # SELL at candle 40, BUY at candle 50


def session(entry_px="100", exit_px="104", exit_status="filled", position="0", at="2026-12-11T15:00:00+00:00", symbol="BTC/USD"):
    return {"file": "synthetic.sqlite", "symbol": symbol, "mode_label": "SYNTHETIC TEST SESSION", "last_event_utc": at,
            "last_broker_confirmation": {"position": position, "at": at},
            "orders": [{"role": "entry", "client_order_id": "e1", "status": "filled", "filled_qty": "2", "avg_fill_price": entry_px},
                       {"role": "stop", "client_order_id": "s1", "status": "cancelled" if exit_status == "filled" else "new", "filled_qty": "0"},
                       {"role": "exit", "client_order_id": "x1", "status": exit_status, "filled_qty": "2", "avg_fill_price": exit_px}],
            "timeline": [{"at": "2026-12-11T14:00:00+00:00", "kind": "decision", "order_id": None, "detail": "TAKE: synthetic reason"},
                         {"at": "2026-12-11T14:00:05+00:00", "kind": "broker_seen", "order_id": "e1", "detail": "filled"},
                         {"at": at, "kind": "broker_seen", "order_id": "x1", "detail": exit_status}]}


def run(monkeypatch, closes=CLOSES, now=None, sessions=None, snapshot=None):
    b = bars(closes)
    monkeypatch.setattr(xs, "_bars", lambda now, symbol="BTC/USD": (b, None))
    now = now or T0 + timedelta(minutes=5 * len(closes) + 1)
    return desk.collect(now=now, snapshot=snapshot, sessions=sessions or {"LIVE": [], "PAPER": []}), b, now


def test_same_signals_as_shadow_scanner_on_the_same_candles(monkeypatch):
    d, b, now = run(monkeypatch)
    shadow = xs.collect(config=xs.CONFIG.parent / "missing.json", now=now)["ut_bot"]["signals"]
    assert [(s["t"], s["signal"]) for s in d["signals"]] == [(s["t"], s["signal"]) for s in shadow] == \
        [(b[50]["t"], "BUY"), (b[40]["t"], "SELL")]
    assert d["signal_source"] == "UT Bot · Local" and d["signals"][0]["stop"] is not None and d["order_submission"] is False


def test_unfinished_candle_gives_no_marker(monkeypatch):
    closes = [100.0] * 40 + [90.0]                                        # the drop is still forming
    d, b, _ = run(monkeypatch, closes, now=T0 + timedelta(minutes=5 * 40 + 2))
    assert d["signals"] == [] and d["freshness"]["last_closed_candle"] == b[39]["t"]


def test_stale_feed_and_flat_account(monkeypatch):
    d, _, _ = run(monkeypatch, now=T0 + timedelta(minutes=5 * 60 + 30), sessions={"LIVE": [], "PAPER": [session()]})
    assert d["freshness"]["status"] == "STALE" and d["freshness"]["age_min"] > 15
    paper = next(x for x in d["books"] if x["source"] == "PAPER")
    assert paper["state"] == "FLAT" and paper["positions"] == [] and paper["orders"] == []
    assert next(x for x in d["books"] if x["source"] == "LIVE")["state"] == "NO RECORD"


def test_working_order_and_open_position(monkeypatch):
    d, _, _ = run(monkeypatch, sessions={"LIVE": [], "PAPER": [session(exit_status="new", position="2")]})
    paper = next(x for x in d["books"] if x["source"] == "PAPER")
    assert paper["state"] == "WORKING ORDER" and {o["role"] for o in paper["orders"]} == {"stop", "exit"}
    assert paper["positions"][0]["protection"] == "stop new"
    assert d["performance"]["PAPER"]["periods"]["all"]["closed_trades"] == 0                # no exit fill, no closed trade


def test_performance_by_source_and_period(monkeypatch):
    s = {"LIVE": [], "PAPER": [session(), session("104", "103", at="2026-11-02T15:00:00+00:00")]}
    snap = {"account": {"realized_pnl": 195.15}, "strategies": [{"trades": 5, "wins": 3, "max_drawdown": 0.006}]}
    d, _, _ = run(monkeypatch, sessions=s, snapshot=snap)
    p = {k: v["periods"]["all"] for k, v in d["performance"].items()}
    assert p["PAPER"]["net"] == 6.0 and p["PAPER"]["closed_trades"] == 2 and p["PAPER"]["win_rate"] == 0.5
    assert p["PAPER"]["max_drawdown"] == 2.0 and p["PAPER"]["fees"] is None and p["PAPER"]["fees_note"]
    assert p["LIVE"]["net"] is None and p["LIVE"]["closed_trades"] == 0  # honest empty, never zero-filled
    assert p["REPLAY"]["net"] == 195.15 and p["REPLAY"]["closed_trades"] == 5
    today = {k: v["periods"]["today"] for k, v in d["performance"].items()}
    assert today["PAPER"]["closed_trades"] == 1 and today["REPLAY"]["net"] is None and today["REPLAY"]["note"]


def test_decisions_fills_and_activity_link_to_records(monkeypatch):
    d, _, _ = run(monkeypatch, sessions={"LIVE": [], "PAPER": [session(), session(symbol="SPY")]})
    assert {f["role"] for f in d["fills"]} == {"entry", "exit"} and all(f["candle"].endswith(":00Z") for f in d["fills"])
    kinds = {a["kind"] for a in d["activity"]}
    assert {"signal", "decision", "order"} <= kinds
    dec = next(a for a in d["activity"] if a["kind"] == "decision")
    assert dec["record"]["detail"] == "TAKE: synthetic reason" and dec["record"]["file"] == "synthetic.sqlite"
    assert [a["at"] for a in d["activity"]] == sorted((a["at"] for a in d["activity"]), reverse=True)


def test_signal_well_pressure_rises_as_price_nears_the_stop(monkeypatch):
    d, b, _ = run(monkeypatch)
    w = d["well"]
    assert w["candle"] == b[-1]["t"] and w["side"] == "ABOVE STOP" and 0 <= w["pressure"] <= 1
    assert w["signals_6h"] == 2 and w["last_signal"]["signal"] == "BUY" and w["atr_pct"] > 0
    toward = w["stop"] + 0.2 * (w["close"] - w["stop"])                  # last candle closes near the stop, still above it
    near, _, _ = run(monkeypatch, CLOSES[:-1] + [toward])
    assert near["well"]["pressure"] > w["pressure"]
    flat, _, _ = run(monkeypatch, [100.0] * 20)                         # still warming up: no stop, no well
    assert flat["well"] is None
