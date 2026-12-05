# Candidate: SPY intraday hold after a large prior-session decline (PROPOSED, never approved)

Written 2026-12-04 after `sector_relative_strength` closed at Stage A. **No data was read for this proposal** (only
file headers and the manifest's coverage). No signal frequency, no return, nothing from validation (2022-01-03 to
2024-06-28) or final (2024-07-01 to 2026-10-30). Not a SPEC: a SPEC.md needs owner approval before any code.

## 1. Draft rule (fixed here so it cannot drift toward the data)

| Item | Draft |
|---|---|
| Signal | Prior session's SPY close-to-close return, from the SIP **daily** bar (adjustment `all`), **<= -1.00 %** |
| Decision time | 10:00:00 ET. The signal was final ~16:15 ET the day before (session close + 15-minute SIP delay) |
| Entry | Long SPY at the 10:01 bar open (1-minute latency, as in the sector plan) + modeled half-spread + slippage |
| Exit | 15:59 bar close (C - 1 on early closes). No overnight hold. One trade per signal day |
| Sizing, halts | `OWNER_BASELINE_2026_11_03`, unchanged. Stop per the baseline's per-trade risk rule |
| Neighbours (robustness, fixed now) | thresholds -0.75 % and -1.50 %; entry 10:31 instead of 10:01 |

## 2. Why the signal is reproducible on the feed we would use

On the free plan live data is IEX in real time, and SIP only after a 15-minute delay. Stage A showed Alpaca's IEX
history is **empty for 2016-2020** and incomplete in 2021, so no SIP-built intraday signal can be checked against IEX
on development dates. This rule avoids the problem instead of measuring it: its only input is **yesterday's SIP daily
bar**, which is more than 15 minutes old at 10:00, so live it is read from the same SIP feed and the same endpoint the
history came from. Entry and exit prices are execution, not signal, and are modeled.

Residual risk: Alpaca's daily close is its consolidated bar, not necessarily the official closing auction; history and
live use the same bar, so the signal matches, but fills near 15:59 are still modeled.

## 3. Data: what is local and what is missing

| Need | Local? | Where |
|---|---|---|
| SPY SIP daily bars 2016-01-04 to 2021-12-31 | Yes, 1,511 rows | `data/history/SPY/sip/all/daily.csv` (manifest: pagination complete) |
| SPY SIP 1-minute bars, regular session | Yes, 2016-01-04 to 2021-12-31 (2015 files are empty) | `data/history/SPY/sip/all/minute/` |
| Adjustment | `all` (splits and dividends), not the project default `raw` | stated in the manifest; the SPEC must keep `all` for the signal |
| SPY quoted spreads at 10:00 and 15:59 | Partly: 6 dates | `feasibility/spread_measurement/FINDINGS_pilot.md` |
| Slippage, fills | No | model assumptions in `trading/costs.py` |
| IEX history (dev period) | No, and Alpaca returns none before 2021 | not needed by this rule (section 2) |
| Validation or final data | Never retrieved | out of scope |

**No download is needed for a development test.**

## 4. What the spread evidence supports (and does not)

- SPY pilot, 6 dates: quoted spread 1 cent most of the time; mean half-spread 0.12-0.25 bp at 10:00-10:16 (B0) and at
  15:57-16:00 (X1). Spread is a small part of the modeled round trip: 2.3 bp base, 6.6 bp stress, 9.6 bp severe.
- It does **not** cover: down days specifically (spreads may widen after a large decline), slippage, or the quote
  semantics A1-A5 (still unanswered). Six dates is a sample, not a distribution.
- Stage A's ETF spreads are irrelevant here (SPY only), except as a reminder that XLF-type spreads can exceed 3 bp.

## 5. Contamination and selection (state in any SPEC)

- Fourth hypothesis on 2016-2021 SPY. 002 saw opening-range breakout returns, which overlap 10:00-15:59 on many days;
  001's diagnostics saw last-30-minute returns by morning sign. Neither split results by the prior day's return, but
  the window is not fresh.
- Chosen after three failures and one cost close-out (selection effect).
- Short-term index reversal is a widely known idea; published support was **not** checked in this session.

## 6. When we drop it (fixed before any data is read)

**Before a backtest (owner or feasibility):**
1. The owner judges the section 5 contamination too strong: drop.
2. A frequency-only count (signal days, no returns) shows fewer than 100 development signal days: drop as untestable.
   Rough power, an assumption not a measurement: with ~150 trades and a 1.2 % standard deviation, only an average
   effect of about 24 bp per trade is detectable (2.49 x sd / sqrt(n)).

**At evaluation (development only; any one rejects):**
3. Net mean after base costs <= 0, or stress-cost net < 0.
4. Expected gross per trade below 13.2 bp (2 x stress cost), the minimum-edge rule.
5. Not better than both benchmarks: (a) SPY 10:01-15:59 on **every** session; (b) the same window on non-signal days.
6. Not positive without its 5 best trades, or the best single day supplies more than 30 % of net P&L.
7. Any neighbour in section 1 flips the sign of net P&L.
8. Maximum drawdown above 3 % (the baseline halt).

## 7. Output the run would produce (for the Strategy Test Bench, port 8765)

Append-only trade log per decision: decision and fill timestamps (UTC + ET), signal value and its source bar,
pre-cost prices and modeled fills, quantity, itemized costs (spread, slippage, fee), gross and net P&L, skipped-trade
reasons, data provenance (manifest path, retrieval time, feed, adjustment). Report: trade count, drawdown, results
under base, stress and severe costs, both benchmarks, best-day and top-5 dependence. Labeled as a simulation on
development data; never a broker result.

## 8. What the owner decides next

Whether this proposal is worth a SPEC (yes or no). If yes, the next step is a SPEC.md draft plus the frequency-only
count in drop rule 2; neither runs before that approval.
