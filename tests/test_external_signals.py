"""External signals receiver and view. SYNTHETIC messages only; no network beyond a loopback test receiver."""

import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone

import pytest

from trading.dashboard import external_signals_view as view
from trading.external_signals import __main__ as rx
from trading.external_signals import core

BAR = "2026-12-11T14:05:00Z"


def post(url: str, body: bytes) -> int:
    """What TradingView does: one HTTP POST of the alert message."""
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def msg(**kw) -> bytes:
    m = core.TEMPLATE | {"symbol": "BTCUSD", "exchange": "COINBASE", "timeframe": "5", "bar_time": BAR,
                         "alert_time": "2026-12-11T14:10:00Z", "price": "90123.5"} | kw
    return json.dumps(m).encode()


def test_parse_buy_and_sell():
    b = core.parse(msg())
    assert b["valid"] and b["signal"] == "BUY" and b["price"] == 90123.5 and b["bar_time_utc"] == BAR and not b["is_test"]
    assert core.parse(msg(signal="sell"))["signal"] == "SELL"
    assert core.parse(msg(price=""))["price"] is None                     # price only when supplied


@pytest.mark.parametrize("body, why", [
    (b"BTCUSD Crossing 90,000.00", "not JSON"),                           # a generic price alert
    (msg(source="price alert"), "does not identify the signal"),
    (msg(signal="HOLD"), "BUY or SELL"),
    (msg(symbol="{{ticker}}"), "placeholders unfilled"),
    (msg(alert_time="yesterday"), "not a timestamp"),
    (msg(price="n/a"), "price is not a number"),
])
def test_invalid_messages_are_explained(body, why):
    p = core.parse(body)
    assert not p["valid"] and why in p["error"]


def test_duplicates_stored_once_and_kept_across_restart(tmp_path):
    db = tmp_path / "s.sqlite"
    con = core.connect(db)
    first, again = core.store(con, msg()), core.store(con, msg())
    assert not first["duplicate"] and again["duplicate"] and again["deliveries"] == 2 and first["id"] == again["id"]
    core.store(con, msg(signal="SELL"))
    bad = core.store(con, b"hello")
    assert not bad["valid"]
    con.close()
    rows = core.rows(core.connect(db))                                    # a fresh connection: nothing lost
    assert [r["signal"] for r in rows] == [None, "SELL", "BUY"] and rows[2]["deliveries"] == 2
    assert rows[0]["raw"] == "hello" and rows[2]["raw"] == msg().decode()


@pytest.fixture
def receiver(tmp_path):
    cfg = {"url": "", "webhook_token": "hook-test", "read_token": "read-test"}
    httpd = rx.make_server(0, cfg, core.connect(tmp_path / "s.sqlite"))
    cfg["url"] = f"http://127.0.0.1:{httpd.server_address[1]}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    (tmp_path / "receiver.json").write_text(json.dumps(cfg))
    yield cfg, tmp_path / "receiver.json"
    httpd.shutdown()


def test_receiver_auth_and_end_to_end_view(receiver, monkeypatch, capsys):
    cfg, path = receiver
    assert post(f"{cfg['url']}/tv/wrong", msg()) == 404
    req = urllib.request.Request(f"{cfg['url']}/alerts", headers={"Authorization": "Bearer nope"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=3)
    assert e.value.code == 401
    hook = f"{cfg['url']}/tv/{cfg['webhook_token']}"
    assert post(hook, msg()) == 200
    assert post(hook, msg(symbol="ETHUSD", signal="SELL")) == 200
    assert post(hook, b"not a signal") == 422
    for body in (msg(exchange="TEST", test=True), msg(exchange="TEST", test=True), json.dumps({"source": "BullishAlgo", "test": True}).encode()):
        post(hook, body)                                                  # TEST BUY, its repeat, and a TEST invalid
    monkeypatch.setattr(view, "_bars", lambda now, symbol: ([{"t": BAR, "o": 1, "h": 2, "l": 0.5, "c": 1.5}], None))
    v = view.collect(path, now=datetime(2026, 12, 11, 15, tzinfo=timezone.utc))
    assert v["status"] == "CONNECTED" and v["real_alert_received"]
    assert [a["symbol"] for a in v["alerts"]] == ["ETHUSD", "BTCUSD"]   # test alerts never in the real history
    assert v["latest"]["symbol"] == "ETHUSD" and v["latest"]["marker"] is None
    assert v["alerts"][1]["marker"] == BAR                                # matched to exactly one drawn candle
    assert {a["is_test"] for a in v["tests"]} == {True} and len(v["tests"]) == 2
    assert any(not a["valid"] for a in v["tests"]) and v["rejected"][0]["raw"] == "not a signal"
    assert "hook-test" not in capsys.readouterr().out                    # the receiver never logs the webhook token
    eth = view.collect(path, now=datetime(2026, 12, 11, 15, tzinfo=timezone.utc), symbol="ETH/USD")
    assert eth["chart"]["symbol"] == "ETH/USD" and eth["alerts"][0]["marker"] == BAR   # the ETHUSD alert, now on its chart
    assert eth["alerts"][1]["marker"] is None and "the chart is ETH/USD" in eth["alerts"][1]["marker_reason"]
    assert view.collect(path, symbol="NOPE/USD")["chart"]["symbol"] == "BTC/USD"        # unknown coins fall back


def test_view_without_receiver(tmp_path, monkeypatch):
    monkeypatch.setattr(view, "_bars", lambda now, symbol: ([], None))
    assert view.collect(tmp_path / "none.json")["status"] == "NOT_CONFIGURED"
    (tmp_path / "r.json").write_text(json.dumps({"url": "http://127.0.0.1:9", "read_token": "x"}))
    assert view.collect(tmp_path / "r.json")["status"] == "UNREACHABLE"


def test_no_broker_or_order_code():
    code = ("import sys, trading.external_signals.__main__, trading.dashboard.external_signals_view;"
            "print(sorted(m for m in sys.modules if 'alpaca_client' in m or 'paper_adapter' in m or 'live_worker' in m))")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "[]"


def test_ut_bot_arrows_on_closed_candles_only():
    from datetime import timedelta
    t0 = datetime(2026, 12, 11, tzinfo=timezone.utc)
    closes = [100.0] * 40 + [90.0] * 10 + [110.0] * 10                   # SYNTHETIC: flat (starts long), drop, rise
    bars = [{"t": (t0 + timedelta(minutes=5 * i)).isoformat().replace("+00:00", "Z"), "o": c, "h": c + 0.5, "l": c - 0.5, "c": c}
            for i, c in enumerate(closes)]
    now = t0 + timedelta(minutes=5 * 59 + 2)                             # the last candle is still forming
    u = view.ut_bot(bars, now)
    assert u["closed_bars"] == 59
    assert [(s["signal"], s["t"]) for s in u["signals"]] == [("BUY", bars[50]["t"]), ("SELL", bars[40]["t"])]
    assert view.ut_bot(bars, now, warmup=60)["signals"] == []            # no arrows during the warm-up
