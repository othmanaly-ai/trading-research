# External Signals: BullishAlgo alerts from TradingView (display only)

Status: **built and tested offline; previewed on 8772; not yet on 8765; no real alert received yet.** The connection is
not live until one genuine BullishAlgo alert is traced from TradingView's alert log to its row on 8765.

Alerts are **display only**. They never feed a strategy, a signal pipeline or an order, and they are not evidence that
the indicator works. Nothing here imports broker or order code; the receiver holds no broker credentials.

## Free option: UT Bot computed locally (no TradingView plan, no tunnel, no account)

The panel also draws **UT Bot** arrows (the free, open-source "UT Bot Alerts" by QuantNomad; default settings key 1,
ATR 10, close) computed by Trading City itself from the same public BTC/USD 5-minute candles, on closed candles only,
with no arrows during a 30-candle warm-up. A "Coin on the chart" picker switches the chart and the UT Bot arrows between
the 36 USD coins with free 5-minute bars on Alpaca (`COINS` in the view; meme coins DOGE, SHIB, PEPE, BONK, WIF, TRUMP;
checked 2026-12-11). TradingView lists many more coins on other exchanges; those have no free source here. They are violet diamonds with a dotted trailing-stop line and their own list,
labelled "computed locally". They are not BullishAlgo and not TradingView alerts; they are display only, never fed to a
strategy or an order, and not evidence that the arrows make money. Code: `ut_bot()` in
`trading/dashboard/external_signals_view.py`. Small differences from TradingView's arrows are expected: different
exchange prices, and the ATR starts from the first candle's range rather than a 10-candle average (hidden by the warm-up).

## How it fits together

```
TradingView alert ──HTTPS POST──> tunnel (HTTPS, port 443) ──> receiver 127.0.0.1:8766 ──> data/external_signals/signals.sqlite
Trading City 8765 ──GET /alerts (Bearer read token)──> receiver          8765 stays local; it is never exposed
```

- Receiver: `trading/external_signals/` (`core.py` parse + store, `__main__.py` server and CLI). Binds to 127.0.0.1 only.
  - `POST /tv/<webhook token>` saves one alert. A wrong path gets 404. Body limit 8 KB.
  - `GET /alerts` needs `Authorization: Bearer <read token>`. `GET /health` says only that it is up.
  - Tokens: `data/external_signals/receiver.json` (git-ignored), created on first start. Never paste them in chat.
- City: `trading/dashboard/external_signals_view.py`, `GET /api/external-signals`, panel "External Signals" in
  **Live shadow scanner**. Candles: Alpaca's public crypto endpoint, BTC/USD 5-minute, last 24 h, no keys sent.
- Tests: `tests/test_external_signals.py` (BUY, SELL, duplicate, invalid, generic price alert, auth, persistence, markers).

What each alert keeps: the original message (verbatim), chart symbol and exchange, timeframe, BUY/SELL, alert time
(`{{timenow}}`), bar time (`{{time}}`), receipt time, price (`{{close}}`) when supplied, and how many times it was delivered.
A repeat delivery of the same signal on the same chart and bar is stored once. A message that does not identify a
BullishAlgo BUY or SELL is kept with its reason under "Rejected messages" and never joins the history.
TEST alerts (`"test": true`) are listed separately, drawn as dashed grey markers and never join the real history.

A marker is drawn only when the alert is BTCUSD on timeframe `5` and its bar time equals a drawn candle's open time.

**Known limit:** the receiver cannot see which TradingView *condition* fired. It trusts that the message template below
is pasted only into BullishAlgo alerts. A price alert given the same template would be mislabelled, so don't do that.

## Owner steps

1. **Claim the indicator** (you sign in yourself): Whop → BullishAlgo → Indicator Access → Claim Indicator. Then on
   TradingView, Indicators → Invite-only scripts → add BullishAlgo to a **BTCUSD, 5-minute** chart.
2. **Check your plan and 2FA.** TradingView sends webhooks only from paid plans, and only with two-factor
   authentication turned on (Profile → Settings → Security). Check your plan under Profile → Subscription.
3. **Look at the alert conditions**: Create alert (clock icon) → Condition → choose BullishAlgo. Note exactly what the
   second dropdown offers:
   - separate **Buy** / **Sell** (or similar) conditions → use the template below, one alert each;
   - only **Any alert() function call** → the indicator writes its own message and ours is ignored. Send one
     example from the alert log first; the parser needs to be adapted to it before anything is shown;
   - nothing usable → BullishAlgo exposes no alert we can receive; tell Claude what you saw.
4. **Start the receiver** (normal PowerShell window, in `C:\TradingProject`):
   `.venv\Scripts\python -m trading.external_signals serve`
5. **Expose it over HTTPS** (needs your decision; see "Hosting" below), then print the Webhook URL in *your* window:
   `.venv\Scripts\python -m trading.external_signals webhook-url https://<your tunnel host>`
6. **Create the BUY alert**:
   - Condition: `BullishAlgo` → its Buy condition; trigger **Once per bar close** (avoids signals that vanish mid-candle).
   - Message (paste exactly):
     `{"source":"BullishAlgo","signal":"BUY","symbol":"{{ticker}}","exchange":"{{exchange}}","timeframe":"{{interval}}","bar_time":"{{time}}","alert_time":"{{timenow}}","price":"{{close}}"}`
   - Notifications → Webhook URL: the URL from step 5.
7. **Create the SELL alert** the same way with the Sell condition and `"signal":"SELL"`.
8. **Deploy the panel to 8765** (restarts only the city server):
   `powershell -ExecutionPolicy Bypass -File results\releases\20261211-external-signals\deploy.ps1`
   Undo: `...\rollback.ps1`.
9. **Confirm live**: when the first alert fires, compare TradingView's alert log (Webhook status column) with the
   newest row under "Real BullishAlgo history". Until then the panel says it is waiting.

Self-test without TradingView (labelled TEST, kept out of the real history; saved straight into the store, because no
code under `trading/` may send an HTTP write):
`.venv\Scripts\python -m trading.external_signals send-test BUY` (also `SELL`, `duplicate`, `invalid`).
To test the public HTTPS path itself, from your own PowerShell window (replace the URL with the one from step 5):
`Invoke-RestMethod -Method Post -ContentType application/json -Uri "<Webhook URL>" -Body '{"source":"BullishAlgo","signal":"BUY","symbol":"BTCUSD","exchange":"TEST","timeframe":"5","alert_time":"2026-12-11T16:00:00Z","test":true}'`

## Hosting (needs the owner's yes; nothing is set up)

TradingView accepts only ports 80/443 over IPv4 and cancels a request after 3 seconds. The receiver itself answers in
milliseconds; the question is how to give it a public HTTPS address. With the options on this PC, alerts sent while the
PC is off or the receiver is stopped are lost (TradingView shows the failure in its alert log).

| Option | Cost | Account | Notes |
|---|---|---|---|
| Cloudflare quick tunnel (`cloudflared tunnel --url http://127.0.0.1:8766`) | free | none | random `*.trycloudflare.com` address that changes on every restart (update both alerts); no uptime promise; needs the `cloudflared` download |
| Cloudflare named tunnel | free tunnel; a domain is about $10/year | Cloudflare | fixed address; same PC-must-be-on limit |
| Small cloud server running the receiver | about $4–6/month | hosting provider | always on; Trading City would pull from it over HTTPS with the read token |
