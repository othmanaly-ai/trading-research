# Recent SPY quote study: PLAN (Q1 and Q2 approved 2026-12-04; collection NOT approved)

**Status:**
- **Q1 (this plan) and Q2 (building and testing the tool offline) approved by the owner on 2026-12-04**, with the
  changes in sections 2-4.
- **Q3 (the 10 collections) is NOT approved.** `python -m trading.quote_study collect` refuses to send any request
  until the owner writes `feasibility/spread_measurement/QUOTE_STUDY_APPROVAL.json` (section 6). Claude never writes it.
- Nothing is scheduled. Orders, broker settings, holdout data and the production dashboard on port 8765 are out of
  scope.

**Purpose:** measure the spread part of SPY execution cost at fixed times on recent full sessions, on two feeds:
**IEX** (what the system would price orders against) and **SIP** (the consolidated quote). Both are **as returned
by Alpaca**. It does not measure slippage, and it is not a backtest input for 2016-2021.

## 0. Labels (every output line carries one)

| Label | What it is | Measured here? |
|---|---|---|
| **QUOTE OBSERVATION** | a displayed bid and ask, as Alpaca returned it; construction partly undocumented (A1-A5 open). Not a fill | yes |
| **MODELED SLIPPAGE** | the assumption in `trading/costs.py` (0.5 / 2.0 / 2.5 bp per side) | no; unchanged |
| **PAPER FILL** | a simulated execution by Alpaca's paper venue; says nothing about live slippage | no; none exist |

Also not measured: **live delivery latency** (how late a real-time quote reaches us), market impact and fills.
Historical quote timestamps support only an **age at each scheduled time**: scheduled time minus the quote's own
timestamp, on Alpaca's clock (semantics A1-A3 unconfirmed).

## 1. What the existing market-hours rehearsal can verify (no new request)

`python -m trading.paper_adapter rehearse` (owner, normal PowerShell, a trading day, 10:30-11:15 ET) makes one
request to `/v2/stocks/SPY/quotes/latest?feed=iex`. It records one quote (bid, ask, sizes, timestamp) and its age
on the broker clock.

| It can verify | It cannot verify |
|---|---|
| the IEX latest-quote endpoint answers in the regular session | any spread distribution: one instant only |
| one quote passes the paper adapter's checks: positive prices and sizes, bid < ask, age <= 5.0 s | the consolidated (SIP) quote |
| the IEX spread at that instant | other times, stressed sessions, slippage, fills, latency |

Reported as "QUOTE OBSERVATION, IEX latest, n = 1". Never as a percentile.

## 2. Collection design (fixed)

| Item | Value |
|---|---|
| Sessions (10 full sessions, fixed) | **2026-12-07, 12-08, 12-09, 12-10, 12-11, 12-14, 12-15, 12-16, 12-17, 12-18** (XNYS; all full days; all after 2026-10-30) |
| When | once per session, at or after **16:20 ET** that day (SIP 15-minute delay plus 5 minutes), or any later day |
| Who | the owner, manually, from normal PowerShell. No scheduler, no background process |
| Scheduled times (ET) | **09:45, 10:01, 10:30, 12:00, 14:00, 15:30, 15:58** |
| Request window per time | `[T - 10 s, T + 50 s]`, ascending order |
| Feeds | `sip` and `iex`, each explicit; never switched on an error |
| Endpoint | `https://data.alpaca.markets/v2/stocks/quotes`, GET, through the read-only client |
| Request caps | **5 pages per cell**; **70 per session**; **700 for the study**. Every HTTP request is counted, rate-limit retries included. A run that crashed without its record counts as 70 |
| Storage cap | **100 MB** across all study folders, **logs included**, checked on actual bytes before every file |
| Budget | **$0**: historical quotes older than 15 minutes, one free endpoint only |
| Output | git-ignored `data/feasibility/quote_study_<date>/` per session; a summary from `python -m trading.quote_study summary` |

## 3. The primary metric: point-in-time spread (matches the paper adapter)

For each session, time `T` and feed:
1. **Coverage through T.** The snapshot is **INCOMPLETE (coverage)** unless the tool can establish that it saw every
   record up to `T`. That holds if pagination finished, or if a record stamped after `T` arrived in ascending order.
   If pagination stopped (page or request cap) with every record so far at or before `T`, it is incomplete.
2. **Select the newest record stamped at or before `T`**, whatever its content. Among equal timestamps, the last one
   returned.
3. **Validate that record** with the paper adapter's own checks (`trading/paper_adapter/quotes.py`; mirrored in
   `trading/quote_study.py` because research tools may not import the order adapter, and a test asserts both give
   the same price and size verdict). Ordering, the cutoff at `T` and age use each stamp's **full precision** (the
   adapter truncates to microseconds): 1 ns after `T` is excluded, exactly `T` qualifies, 5 s + 1 ns is stale:
   - bid, ask, bid size and ask size all positive;
   - bid < ask;
   - age `T - stamp` <= 5.0 s. Exactly 5.0 s passes.
4. **Usable** only if every check passes. Otherwise the observation is **unusable**, with one reason:

| Reason | Meaning |
|---|---|
| NOT REQUESTED (cap) | the study or session request cap was reached first |
| REFUSED (HTTP n) | the provider refused; nothing retried beyond the client's bounded rate-limit retry |
| INCOMPLETE (coverage) | records through `T` could not be established (step 1) |
| NO RECORD AT OR BEFORE T | nothing was stamped in `[T - 10 s, T]` |
| LOCKED | newest record has bid = ask |
| CROSSED | newest record has bid > ask |
| INCOMPLETE QUOTE | a price or size is missing, zero or negative |
| STALE (> 5 s) | newest record is older than 5.0 s at `T` |
| TIMESTAMP INVALID | newest record's time cannot be read |

An older valid quote **never** replaces a newer invalid one. Unusable counts are reported beside every result.

## 4. Secondary metric: time-weighted spread (reported separately)

- Over `[T, T + 50 s]`, step-wise: each record holds until the next one. The record in force at `T` is the one from
  step 2.
- Only valid intervals count (positive prices and sizes, bid < ask). The share of valid time is reported.
- Reported only when the whole window was received (pagination finished). Otherwise: INCOMPLETE (page cap).
- **Not comparable one-to-one with the 2016-2021 pilot:** the pilot's windows ran 3 to 16 minutes, these run
  50 seconds, on recent dates and on both feeds.

## 5. Reporting

- **Grid per feed:** rows are the 7 times, columns the 10 sessions. Each cell shows a spread or exactly one reason;
  totals of usable / scheduled per time and per feed.
- **Point-in-time percentiles:** cents and bp of mid, nearest-rank, on usable observations only, `n` beside every
  figure.
  - Per time and feed (n <= 10): median and maximum, or **INSUFFICIENT (n of 10)** if fewer than 8.
  - Per feed, all times (n <= 70): p50, p90, p95 and maximum. p99 only if n >= 100 (never in this study).
- **IEX vs SIP (as returned by Alpaca):** matched pairs = same session and time, both usable. The report states the
  number of complete matched pairs, the median and p90 of (IEX spread - SIP spread), and the share of pairs where
  IEX's bid and ask both equal SIP's.
- **Time-weighted:** per time and feed, the median of the window means and the median valid-time share, in a
  separate table.

## 6. Approval file for the collection (owner only)

`feasibility/spread_measurement/QUOTE_STUDY_APPROVAL.json`:

```json
{"decision": "Q3", "approved": true, "approved_by": "owner", "date": "YYYY-MM-DD", "scope": "10 SPY quote collections as in QUOTE_STUDY_PLAN.md"}
```

The tool checks `decision` and `approved`. It also refuses if this plan is uncommitted or changed, if the date is not
in section 2, if that session was already collected, or if it is earlier than 16:20 ET on that date.
