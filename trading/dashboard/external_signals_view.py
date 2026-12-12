"""External Signals for Trading City (GET /api/external-signals). DISPLAY ONLY.

Pulls saved BullishAlgo alerts from the separate webhook receiver (trading/external_signals, authenticated read token)
and public 5-minute candles for one chosen coin (COINS) from Alpaca's crypto data endpoint (no keys sent). Never imports broker or order
code, never loads broker credentials, and no alert feeds a strategy, a signal pipeline or an order.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trading.external_signals.core import CONFIG

LABEL = ("EXTERNAL SIGNALS · display only: third-party BullishAlgo alerts from TradingView. They never feed a strategy, "
         "a signal or an order, and they are not evidence that the indicator works.")
CHART = {"timeframe": "5", "minutes": 5, "hours": 24,
         "source": "Alpaca crypto 5-minute bars (public, no keys). TradingView's exchange may print slightly "
                   "different prices; markers are matched by candle time only."}
# Every USD coin with free 5-minute bars on Alpaca's public crypto endpoint (checked 2026-12-11). TradingView lists
# far more coins across many exchanges; those have no free source here. MEME marks the meme coins for the picker.
COINS = ("BTC/USD", "ETH/USD", "SOL/USD", "XRP/USD", "DOGE/USD", "ADA/USD", "AVAX/USD", "LINK/USD", "DOT/USD", "LTC/USD",
         "BCH/USD", "UNI/USD", "AAVE/USD", "ARB/USD", "POL/USD", "FIL/USD", "GRT/USD", "LDO/USD", "HYPE/USD", "ONDO/USD",
         "RENDER/USD", "CRV/USD", "SUSHI/USD", "BAT/USD", "XTZ/USD", "YFI/USD", "SKY/USD", "SHIB/USD", "PEPE/USD",
         "BONK/USD", "WIF/USD", "TRUMP/USD", "PAXG/USD", "USDC/USD", "USDT/USD", "USDG/USD")
MEME = ("DOGE/USD", "SHIB/USD", "PEPE/USD", "BONK/USD", "WIF/USD", "TRUMP/USD")
BARS_URL = "https://data.alpaca.markets/v1beta3/crypto/us/bars"
_cache: dict = {}                                     # symbol -> (monotonic time, bars, error)


def _get(url: str, headers: dict | None = None, timeout: float = 4) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=timeout) as r:
        return json.loads(r.read())


def _bars(now: datetime, symbol: str = "BTC/USD") -> tuple[list, str | None]:
    hit = _cache.get(symbol)
    if hit and time.monotonic() - hit[0] < 60:
        return hit[1], hit[2]
    start = (now - timedelta(hours=CHART["hours"])).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        d = _get(f"{BARS_URL}?symbols={symbol}&timeframe=5Min&limit=1000&start={start}")
        bars, err = d.get("bars", {}).get(symbol, []), None
    except Exception as exc:                          # the panel still shows alerts without the chart
        bars, err = [], f"candles unavailable: {type(exc).__name__}"
    _cache[symbol] = (time.monotonic(), bars, err)
    return bars, err


def _marker(a: dict, candles: set[str], symbol: str = "BTC/USD") -> tuple[str | None, str]:
    """The candle an alert belongs to, only when its chart, timeframe and bar time match one drawn candle exactly."""
    if re.sub(r"[^A-Z]", "", (a.get("symbol") or "").upper()) != symbol.replace("/", ""):
        return None, f"not on the chart: symbol {a.get('symbol')} (the chart is {symbol})"
    if a.get("timeframe") != CHART["timeframe"]:
        return None, f"not on the chart: timeframe {a.get('timeframe')} (the chart is 5-minute)"
    if not a.get("bar_time_utc"):
        return None, "no bar time in the alert: cannot match a candle"
    if a["bar_time_utc"] not in candles:
        return None, "no drawn candle at the alert's bar time (outside the last 24 h, or not on the 5-minute grid)"
    return a["bar_time_utc"], "matched by candle open time"


UT_BOT = {"key_value": 1.0, "atr_period": 10, "warmup_bars": 30,
          "label": "UT BOT · computed locally by Trading City from the candles above, default settings (key 1, ATR 10, close). "
                   "Display only: not BullishAlgo, not a TradingView alert, never fed to a strategy or an order, and not "
                   "evidence that the arrows make money."}


def ut_bot(bars: list[dict], now: datetime, key: float = 1.0, period: int = 10, warmup: int = 30) -> dict:
    """UT Bot Alerts (QuantNomad, open source) on closed candles only: an ATR trailing stop; BUY when the close crosses
    above it, SELL when it crosses below. ATR is Wilder's average (Pine's atr). The first `warmup` candles give no arrows."""
    closed = [b for b in bars if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) + timedelta(minutes=5) <= now]
    stops, signals, atr, prev_stop = [], [], None, 0.0
    for i, b in enumerate(closed):
        c = b["c"]
        tr = b["h"] - b["l"] if i == 0 else max(b["h"] - b["l"], abs(b["h"] - closed[i - 1]["c"]), abs(b["l"] - closed[i - 1]["c"]))
        atr = tr if atr is None else atr + (tr - atr) / period   # shortcut: seeds with the first range, not Pine's 10-bar SMA; warm-up hides the gap
        loss, c1 = key * atr, closed[i - 1]["c"] if i else c
        if c > prev_stop and c1 > prev_stop:
            stop = max(prev_stop, c - loss)
        elif c < prev_stop and c1 < prev_stop:
            stop = min(prev_stop, c + loss)
        else:
            stop = c - loss if c > prev_stop else c + loss
        if i >= warmup:
            if c > stop and c1 <= prev_stop:
                signals.append({"t": b["t"], "signal": "BUY", "close": c, "stop": float(f"{stop:.6g}")})
            elif c < stop and c1 >= prev_stop:
                signals.append({"t": b["t"], "signal": "SELL", "close": c, "stop": float(f"{stop:.6g}")})
            stops.append({"t": b["t"], "stop": float(f"{stop:.6g}")})
        prev_stop = stop
    return {"signals": signals[::-1], "stop": stops, "closed_bars": len(closed), "atr": atr}


def collect(config: Path = CONFIG, now: datetime | None = None, symbol: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    symbol = symbol if symbol in COINS else "BTC/USD"
    out = {"label": LABEL, "orders": "NONE: external alerts never place, change or cancel orders",
           "checked_utc": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
           "chart": dict(CHART) | {"symbol": symbol, "coins": COINS, "meme": MEME}}
    alerts, status, detail = [], "NOT_CONFIGURED", "No receiver set up yet (python -m trading.external_signals serve)."
    if config.is_file():
        cfg = json.loads(config.read_text(encoding="utf-8"))
        try:
            alerts = _get(f"{cfg['url'].rstrip('/')}/alerts", {"Authorization": f"Bearer {cfg['read_token']}"}, 3)["alerts"]
            status, detail = "CONNECTED", "Receiver answered the authenticated pull."
        except urllib.error.HTTPError as exc:
            status, detail = "REFUSED", f"Receiver refused the pull (HTTP {exc.code})."
        except Exception as exc:
            status, detail = "UNREACHABLE", f"Receiver not reachable ({type(exc).__name__}). Is it running?"
    bars, err = _bars(now, symbol)
    candles = {b["t"] for b in bars}
    for a in alerts:
        a["marker"], a["marker_reason"] = _marker(a, candles, symbol) if a["valid"] else (None, "invalid message")
    real = [a for a in alerts if a["valid"] and not a["is_test"]]
    out |= {"status": status, "status_detail": detail, "latest": real[0] if real else None, "alerts": real,
            "tests": [a for a in alerts if a["is_test"]], "rejected": [a for a in alerts if not a["valid"] and not a["is_test"]],
            "real_alert_received": bool(real)}
    out["chart"] |= {"bars": bars, "error": err}
    out["ut_bot"] = dict(UT_BOT) | ut_bot(bars, now, UT_BOT["key_value"], UT_BOT["atr_period"], UT_BOT["warmup_bars"])
    return out
