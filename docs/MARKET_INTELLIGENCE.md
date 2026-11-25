# Market Intelligence: Macro Event Replay

Status: IMPLEMENTED and TESTED OFFLINE (2026-11-25). Verified only in a separate read-only preview instance whose
frontend is built into its own folder. The production `dashboard/web/dist` and the API are deployed together at
the planned city-server restart.

Where: city dashboard > Research desk > **Market intelligence** tab (`?view=desk&desk=intel&event=<id>`).
Endpoint: `GET /api/market-intel[?event=<id>]` (`trading/dashboard/market_intel.py`). GET only; computed per request.

## What it shows

- **Watchlist**: SPY, QQQ, IWM, with each stored series' feed, adjustment and retrieval time read from its
  `manifest.json`. A symbol with nothing stored is shown as "no local data". Today only SPY (SIP,
  `adjustment=all`, 2016-01-04 to 2021-12-31) is stored.
- **Macro events**: from the hand-entered fixture `dashboard/macro_calendar.json`. Each row has the release name, the
  scheduled time in America/New_York (with its UTC offset), the source link, the bars' retrieval time and the bar
  coverage per symbol. Forecast, actual and previous stay blank unless the fixture stores a value.
- **Historical Replay** of one event: a chart from 30 min before to 60 min after the release, with a release marker,
  the recorded closes at +1/+5/+15/+30 min against the last bar before the release, the coverage, and any missing
  minutes as red bands. The line breaks at every missing minute; nothing is filled.

## Rules (see the module docstring)

- Local files only: no network request, no Alpaca call, no credentials, no broker imports.
- The feed label comes from provenance (`actual_feed`, else `requested_feed` marked as requested), never from a
  folder name.
- Only development-period data is read: the chart, the coverage, the spreads, the next-bar search and the
  first/last-bar metadata are all limited to the development period's New York calendar days. A stored file
  wholly outside the period (judged from its name: raw month files hold one New York calendar month of sessions,
  minute and quote files one session date) is never opened. In a file that straddles the boundary, each row's
  timestamp is checked before any price is read. A release after that period is
  WITHHELD and returns its status with no bar metadata. A bar from a held-out period never appears in a response.
- A release before a series' first development-period bar shows BEFORE DATA and names that bar.
- Pre-market releases use the `raw/` all-hours files. Where a fetch chunk began at the open, pre-market minutes are
  not stored, so the window shows NO BARS IN WINDOW plus the next stored bar (for example 2016-04-01).
- Spreads are shown only if `<series>/quotes/<date>.csv` (timestamp_utc, bid, ask) covers every minute of the
  window. No quotes are stored today, so the view says "not available".
- No signals, recommendations or results. The price changes describe what the stored bars recorded.

## Calendar fixture

Each entry links to the agency's official archived release: the BLS news-release archives, Federal Reserve press
releases (for 2015-12-16, the Fed's December 15-16, 2015 meeting archive, which gives the 2:00 p.m. release time),
and BEA news. On 2026-11-25 every scheduled date and time was confirmed by reading that page, and `source_check`
records what was confirmed. The file is marked `"verified_against_source": true` for dates and times only.
Forecast, actual and previous values are not stored.

Q4 2018 GDP (2019-02-28) is marked rescheduled. Because of the shutdown, BEA's one "initial" estimate replaced
both scheduled estimates: the advance estimate due 2019-01-30 and the second estimate due 2019-02-28.

Tests: `tests/test_market_intel.py` (synthetic fixtures: pre-market release, missing data, rescheduled event,
daylight-saving boundary, provenance, spreads, held-out periods, files outside the period never opened, endpoint).
