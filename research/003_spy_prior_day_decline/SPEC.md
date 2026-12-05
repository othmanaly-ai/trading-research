# Experiment 003 (spec v1.0): SPY intraday hold after a prior-session decline of 1.00% or more

Spec version: **1.0, 2026-12-04. APPROVED by the owner (O1) for this text and one offline counts-only check (O4).**
Draft r2 plus the owner's final change: A5 is deterministic (section 6). Fingerprint and commit: `SPEC_LOCK.json`.
Approval covers **counts only**: no trade outcome, backtest, download, holdout data or order. A backtest needs a
separate owner decision (O6). Candidate record: `research/candidates/spy_prior_day_decline/`.

- **Question this experiment answers:** does the prior-day-decline filter add value beyond simply holding SPY in the
  same intraday window (10:01 to the last minute) on every session, or on the sessions the filter skips?
- **Status of the evidence it can produce:** the 2016-2021 development period has been used by 001, 002 and their
  diagnostics. This experiment is **exploration on reused data**. A development pass can only justify asking the owner
  for one validation run. It is never evidence of profit.
- **Held-out data:** validation (2022-01-03 to 2024-06-28) and final (2024-07-01 to 2026-10-30) have never been
  retrieved and stay locked (`trading/experiment.py` `PERIODS`). This spec does not request them.

## 1. Data

| Item | Value |
|---|---|
| Symbol, feed | SPY, Alpaca **SIP** (`feed=sip`) |
| Adjustment | **`adjustment=all`** (splits and cash dividends), for daily and minute bars, as stored |
| Daily bars | `data/history/SPY/sip/all/daily.csv`, 1,511 sessions 2016-01-04 to 2021-12-31, retrieved 2026-11-04 00:12 UTC, manifest `pagination_complete: true` |
| Minute bars | `data/history/SPY/sip/all/minute/<date>.csv`, regular session `[open, close)` per XNYS |
| Dividends | `data/feasibility/execution_20261104T230142Z/corporate_actions.json`: 21 SPY cash dividends, ex-dates 2016-06-17 to 2021-09-17. **Gap:** at least 3 quarterly ex-dates in 2016-2021 are not in it (the feasibility check lists which) |
| Calendar | `exchange_calendars` XNYS: sessions, early closes |
| Period | development only: 2016-01-04 to 2021-12-31 |
| Fingerprints | SHA-256 of `daily.csv`, `manifest.json` and the dividends file are recorded in the lock at approval |

Notation: `d` is a session. `d-1` and `d-2` are the two XNYS sessions immediately before `d` (by calendar, never by
which bars happen to exist). O = 09:30 ET, C = 16:00 ET (13:00 on early closes). Bar `t` covers `[t, t+1 min)` and
is observable at `t+1 min`.

## 2. Signal and when each input becomes available

**Signal:** `r(d) = close_all(d-1) / close_all(d-2) - 1`, the prior session's close-to-close return from the two
SIP daily bars with `adjustment=all`. **Signal day:** `r(d) <= -0.0100`, compared unrounded (-1.00% exactly
qualifies).

| Input | Becomes final | Available to a live process (free plan: SIP delayed 15 min) | Used at |
|---|---|---|---|
| `close_all(d-2)` | close of `d-2` | from about 16:15 ET on `d-2` | 10:00 ET on `d` |
| `close_all(d-1)` | close of `d-1` (16:00, or 13:00 early close) | from about 16:15 ET (13:15) on `d-1` | 10:00 ET on `d` |
| Decision price `P_D` = close of the 09:59 bar on `d` | 10:00:00 on `d` | SIP at 10:15 (delayed); **not needed for the signal**, used for sizing only (section 3) | 10:00 |
| Entry price: open of the first bar in [10:01, 10:03] | modeled | n/a (execution) | 10:01 |

Both closes are at least 17 hours old at the decision, so a live process reads them from the **same SIP feed and
endpoint** the history came from (`/v2/stocks/bars`, `timeframe=1Day`, `feed=sip`, `adjustment=all`). No IEX data
enters the signal.

**IEX finding (context, not an input):** Stage A (`data/feasibility/sector_stage_a_20261204T232438Z/`) requested IEX
1-minute bars for nine sector ETFs on six sampled development dates. Alpaca returned **no bars** for the five dates
in 2016-2020 and fewer than 30 of 30 morning bars per ETF on 2021-04-23. This is a finding for those symbols and dates
only; SPY on IEX was not requested. It is why this rule uses no intraday signal: a SIP-built intraday signal could not
be checked against the IEX feed live trading would see.

### Data handling rules (fixed now)

| Case | Rule |
|---|---|
| **Dividends** | `adjustment=all` makes `r(d)` a total return: when `d-1` is an ex-date, the dividend is added back, so the ex-date price drop alone cannot create a signal. Intraday returns on `d` are unaffected (one adjustment factor applies to a whole session). Prices and share counts are on the adjusted scale, not the prices traded at the time; reports say so. **Sensitivity (reported, not a gate):** results excluding sessions whose `d-1` is an ex-date. Live caveat: whether Alpaca applies the `d-1` factor by 10:00 on `d` is unverified; a live version must compute the total return from raw bars plus the announced dividend and skip the day if the two methods fall on different sides of -1.00%. |
| **Bar revisions** | The stored files are frozen and fingerprinted; nothing is re-fetched. A live daily bar may differ from a later revised one; this cannot be measured on development data. The feasibility check reports how many sessions have `r(d)` within 0.05 percentage points of the threshold (borderline: a small revision could flip them). |
| **Missing daily bar** for `d-1` or `d-2` | No trade, logged "data: prior close missing". The session is not used to look further back. |
| **Missing minute bars** | Decision needs the 09:59 bar (sizing). Missing: no trade, "data: no decision price". Entry: first existing bar starting in [10:01, 10:03]; none: "data: no entry price". |
| **Missing exit bar** | No fill is invented. Exit at the first actual later bar in the session; if none, at the next session's first bar, logged "unresolved: missing exit bar" (002's carry rule). |
| **Early closes** | `d` early close: same entry; exit at C - 1 = 12:59 bar open. `d-1` early close: its 13:00 close is used unchanged. |
| **Structural checks** | Every bar used passes 002's `Checks`: no duplicates, ordered, finite, valid OHLC, positive prices, volume >= 0. A failure means no trade for that session, logged. |

## 3. Trade rules (primary configuration)

| Step | Rule |
|---|---|
| Decision | 10:00:00 ET on a signal day `d` that passes section 2's data rules |
| Size | shares = floor(min of): risk `0.001 x E_D / (0.01 x P_D + RT_D)`; notional cap `0.05 x E_D / P_D`; gross `(0.10 x E_D - exposure in use) / P_D`; participation `0.01 x` median volume of the 30 bars ending 10:00. `E_D` = equity after costs; `RT_D` = modeled round-trip cost per share. **5% notional is a cap, not a fixed size:** actual size varies with equity, share rounding, volume and the other limits, and can be zero (no trade, logged "risk: size") |
| Entry | buy at the open of the entry bar (section 2) x (1 + per-side cost) |
| Protective stop | **1.0% below `P_D`**: a modeling assumption kept by the owner (O2), touch counts, a gap below fills at the bar open |
| Scheduled exit | sell at the **open of the bar starting C - 1** (15:59, or 12:59) x (1 - per-side cost) - sell fee: a modeling assumption kept by the owner (O3). A market order sent at 15:59 cannot be assumed to get the 15:59 close; the official closing price is a reported sensitivity only |
| Account controls | `OWNER_BASELINE_2026_11_03`: $100,000 start, 0.50% daily loss, 3% drawdown halt (permanent), 5% notional, 10% gross, 2 positions, no leverage |
| Frequency | at most one trade per session; long only; no overnight hold except an involuntary carry (section 2) |

**Change from PROPOSAL.md:** the proposal said "exit at the 15:59 bar close"; this spec uses the 15:59 bar **open**,
as experiment 002 did, because it is a price a 15:59 order could plausibly reach. The owner kept it as a modeling
assumption (O3).

## 4. Costs (visible, fixed, identical in every arm)

| Tier | Half-spread | Slippage | Sell fee | Round trip |
|---|---|---|---|---|
| base | 0.5 bp | 0.5 bp | 0.3 bp | **2.3 bp** |
| stress | 1.0 bp | 2.0 bp | 0.6 bp | **6.6 bp** |
| severe | 2.0 bp | 2.5 bp | 0.6 bp | **9.6 bp** |

Source: `trading/costs.py`, unchanged. What supports them, and what does not:
- **Spread:** the SPY pilot (`feasibility/spread_measurement/FINDINGS_pilot.md`) measured a mean half-spread of
  0.12-0.25 bp at 10:00-10:16 and 15:57-16:00 on **six** dates. It is preliminary: six days, provisional quote
  semantics (A1-A5 unanswered), and **no signal days by construction**. Spreads on the day after a 1% decline are
  unmeasured and may be wider.
- **Slippage and fees:** assumptions, not measurements. Paper fills would not measure live slippage either.
- **Reported for every arm:** the break-even round-trip cost (the cost at which mean net per trade is zero).

## 5. Comparisons: does the filter add value?

All arms use **the same entry, exit, stop, sizing rule, costs and account controls**; only the set of sessions
differs.

| Arm | Sessions | Role |
|---|---|---|
| **S** (strategy) | signal sessions | the rule |
| **N** (non-signal days) | sessions passing section 2's data rules that are not signal days | **primary comparison**: what the filter skips |
| **A** (all days) | every session passing section 2's data rules | **context only**: simply holding SPY 10:01 to C - 1. A contains S, so S - A mixes the effect with itself and is never a gate |

**Unit of comparison: net return per dollar of entry exposure.** For each trade, `x = net_pnl / (shares x
entry_fill)`, after modeled costs at the stated tier. Arm results are equal-weighted means of `x` over that arm's
trades. This removes the effect of different position sizes (equity, rounding, volume and the other caps). Account
P&L, equity curve and drawdown are reported **separately** for each arm and are never used to compare arms, because
the arms trade on very different numbers of sessions.

### 5.1 The one primary test

`Delta = mean(x | S) - mean(x | N)` at **base** costs.

- **Uncertainty, allowing for clustering.** Signal days bunch in volatile periods (several in one month), so trades
  are not independent. The interval comes from a **calendar-month block bootstrap**: resample the development months
  with replacement (each month keeps all its S and N trades together), 10,000 draws, seed 20261204, recompute `Delta`.
- **Pass:** the one-sided 95% lower bound of `Delta` (the 5th percentile of the bootstrap draws) is **> 0**.
- This is the only hypothesis test in the experiment. One-sided, 5%, decided once on the primary configuration.

### 5.2 Multiple-testing policy

- One primary test (5.1). No other p-value or interval is used to decide anything.
- The other development rules (section 7) are **additional requirements that must all hold**. Requiring more
  conditions can only make a pass harder, so they do not inflate the false-pass rate of the primary test.
- Neighbours (-0.75%, -1.50%, entry 10:31) and sensitivities are robustness checks: sign only, never a second chance,
  never promoted, no intervals.
- No other threshold, window, stop or exit is evaluated under this spec. Every run, including failures, is logged.
  A changed rule is a new hypothesis with its own spec.
- The reuse of 2016-2021 by 001 and 002 is a selection effect that no correction removes; it is why a pass permits
  only a validation request (section 7).

### 5.3 Clustering and volatility (reported, not gates)

- Signal sessions per year and per calendar month (count of months with at least one signal; largest month).
- `Delta` within terciles of trailing 20-session close-to-close volatility, measured from daily closes up to `d-1`
  only (known before the decision). This shows whether any difference is just "high-volatility days", which the
  filter would select mostly by being in volatile periods.
- Leave-one-year-out `Delta`; S's best day share of S net P&L; S without its 5 best trades.
- S - A, and S's percentile among 10,000 random year-matched subsets of A of the same size (descriptive context).

## 6. Sample size and power (an estimate built on stated assumptions)

**The 100-session floor is not power.** It only decides whether the check passes (section 8, A2). Whether the test
could detect a useful edge is a separate question, and the answer rests on assumptions that are not measured:

| Assumption | Value used | Why it is an assumption |
|---|---|---|
| Useful edge for `Delta` | 13.2 bp per dollar of exposure (2 x the stress round trip) | an economic choice, fixed now |
| sd of `x` on signal days | 0.8% to 1.5% | not measured: measuring it means looking at outcomes |
| N's sample | much larger than S's, so S's variance dominates | follows from the counts |
| Clustering | design effect `DE = 1 + (m - 1) x rho`, `m` = mean signals per signal month, `rho` = 0 to 0.2 | `rho` (how alike trades in one month are) is not measured |
| Test | one-sided 5%, 80% power: `n* = DE x (2.487 x sd / 13.2 bp)^2` | standard normal approximation |

| sd (illustrative; A5 uses the rule below) | n* with no clustering (DE = 1) | n* with DE = 1.4 (e.g. m = 3, rho = 0.2) |
|---|---|---|
| 0.8% | 227 | 318 |
| 1.0% | 355 | 497 |
| 1.2% | 511 | 716 |
| 1.5% | 799 | 1,119 |

The check (section 9) supplies the real usable count and `m`; `sd` and `rho` stay assumptions until a backtest.

**O5, decided by the owner (2026-12-04): defer any underpowered backtest. A5 is deterministic (fixed 2026-12-04):**

`n_required = ceil( DE x ( (z_0.95 + z_0.80) x sd / E )^2 )`, with `DE = 1 + (m - 1) x rho`

| Input | Value |
|---|---|
| `z_0.95 + z_0.80` | 1.6448536 + 0.8416212 = 2.4864748 (exact normal quantiles, `statistics.NormalDist`) |
| `sd` | **0.008** (0.8%, the lowest predeclared value) |
| `E` | **0.00132** (13.2 bp) |
| `rho` | **0.2** |
| `m` | eligible -1.00% signal sessions / number of calendar months with at least one eligible -1.00% signal |
| rounding | `ceil` on the final product only, to a whole session |

- **Cutoff:** A5 passes if eligible -1.00% signal sessions >= `n_required`. Otherwise A5 records
  **deferred: underpowered**, and no backtest runs under this spec.
- **Zero eligible signals:** `m` is not calculated; A5 records the shortfall (0 against the unclustered floor
  `ceil((2.4864748 x 0.008 / 0.00132)^2)` = 228) as deferred: underpowered.
- The check reports the formula, every input, `n_required`, and the actual count together.
- The counts-only check never starts a return test, whatever A5 says; a backtest needs its own owner approval (O6).

## 7. Development acceptance (all required; any failure closes this version)

| Rule | Requirement |
|---|---|
| D1 | **Primary test (5.1):** lower bound of `Delta` at base costs > 0 |
| D2 | `Delta` > 0 at **stress** costs (point estimate) |
| D3 | S mean gross per dollar of exposure >= 13.2 bp (minimum economic edge) |
| D4 | S account: net return > 0 at base and >= 0 at stress; no drawdown halt; max drawdown (intraday marks) <= 3% |
| D5 | S net P&L at base > 0 without its 5 best trades; best day <= 30% of S net P&L |
| D6 | `Delta` at base > 0 with each single year removed |
| D7 | Neighbours, each `Delta` at base > 0 and S account with no halt: threshold -0.75%; threshold -1.50%; entry 10:31 (decision 10:30, `P_D` = 10:29 close) |

Reported, not gates: section 5.3, severe-cost results, the official-close sensitivity, the ex-dividend-excluded
sensitivity, the realized sd and month clustering, and the power figures recomputed with them. A pass permits only a
request to the owner for **one** validation run of the unchanged primary.

## 8. Abandon the idea (fixed now, before any data is counted)

**From the counts-only check (no outcome computed):**
- A1. The owner judges the reuse of 2016-2021 too contaminated (001 saw last-30-minute returns by morning sign; 002
  saw breakout returns that overlap 10:00-15:59 on many days).
- A2. Fewer than **100** signal sessions at -1.00% that are **eligible by coverage** (section 9).
- A3. More than **10%** of signal sessions at -1.00% are not eligible by coverage.
- A4. More than **60%** of eligible signal sessions fall in one calendar year.
- A5. Eligible -1.00% signal sessions below `n_required` (section 6, deterministic): **not abandoned, deferred**. No
  backtest runs under this spec; the record says "deferred: underpowered".

**After a separately approved development backtest:** any failure of D1-D7 closes this version. Nothing is retuned.

## 9. The counts-only check (approved O4: offline, once)

Command, offline, no network: `python -m trading.prior_day_feasibility`. It refuses to run if this file's SHA-256
differs from `SPEC_LOCK.json`.

### 9.1 What it may read

| Source | Allowed | Never opened |
|---|---|---|
| `data/history/SPY/sip/all/daily.csv` | `session_date` and `close` only, used solely as the two prior closes `close(d-1)`, `close(d-2)` that classify each session `d` | `open`, `high`, `low`, `volume`, `trade_count`, `vwap` |
| `data/history/SPY/sip/all/minute/<d>.csv` | the `timestamp_utc` column only (via a column filter, so no other column is parsed) | every price, volume, count and vwap column; any minute file outside the development period |
| `data/history/SPY/sip/all/manifest.json` | retrieval time, feed, adjustment, period, file list | nothing else needed |
| `data/feasibility/execution_20261104T230142Z/corporate_actions.json` | SPY `ex_date` values only | dividend amounts |
| XNYS calendar | session dates, open and close times | |

Every daily close is read, because each one is the prior close of some later session. The check therefore outputs
**only aggregate counts**, never a per-date list and never which signal sessions follow which: `r(d+1)` is `d`'s own
close-to-close change, so linking consecutive sessions would reveal how a signal-day trade ended.

### 9.2 Eligible by coverage

A session `d` is **eligible by coverage** when all of these hold, from timestamps only:
1. `d` is an XNYS development session, and its two prior XNYS sessions have daily bars with a close.
2. A 09:59 bar timestamp exists on `d` (decision price bar, for sizing).
3. At least one bar timestamp starts in [10:01, 10:03] on `d` (entry bar).
4. A bar timestamp starting at C - 1 (15:59, or 12:59 on an early close) exists on `d` (scheduled exit bar).

This is **not** execution eligibility. Structural price checks, the participation volume, stop touches, fills and any
return are **reserved for a separately approved backtest**, which may find fewer usable sessions.

### 9.3 The checklist (the only outputs)

| # | Count | Feeds |
|---|---|---|
| 1 | Development XNYS sessions; sessions with both prior closes; sessions eligible by coverage, with a count per failed coverage condition (9.2, 1-4) | A3 |
| 2 | Signal sessions at -1.00%, -0.75%, -1.50%: total and per year | A2, A4 |
| 3 | Eligible-by-coverage signal sessions at each threshold: total and per year | A2, A4 |
| 4 | Calendar months with at least one eligible signal at -1.00%; the largest count in one month; mean `m` per signal month | section 6 power |
| 5 | Borderline sessions: `r(d)` within 0.05 percentage points of each threshold | revision sensitivity |
| 6 | Signal sessions whose `d-1` is a stored ex-date; quarterly ex-dates expected in 2016-2021 but missing from the dividends file | dividend handling |
| 7 | Signal sessions where `d` or `d-1` is an early close | early-close handling |
| 8 | A2, A3, A4 results (pass or abandon); A5 (pass, or deferred: underpowered) with the formula, inputs, `m`, `n_required` and the actual count | owner decision |

Plus provenance: SHA-256 of every file read, the columns actually parsed, code commit, and the spec hash.
Output: git-ignored `results/feasibility/prior_day_decline_<UTC>/counts.json` and the same lines on screen.

### 9.4 What it must not do

- Open any price, volume or vwap of session `d`, or compute any return on or after `d`'s decision.
- Output a per-date list, a sequence or run length of signal sessions, or anything joining `d` and `d+1`.
- Request data, touch validation or final dates, or write anything outside its own output folder.
- Start a backtest or any return calculation, whatever the counts are.

**Before it runs:** append to `research/EXPLORATION_LOG.md`: "SPY 2016-2021: prior-day decline counts at three
thresholds from daily closes; minute-file timestamps for coverage; no prices on decision days, no outcome returns."
**Tests before it runs (synthetic files only):** it parses only the allowed columns; a price column in a minute file is
never read (a file whose prices are invalid still counts); no output holds a date list; results match a hand-counted
synthetic calendar.

## 10. Owner decisions

| # | Decision | Status |
|---|---|---|
| O1 | Approve this spec text | **approved** (owner, 2026-12-04) |
| O2 | Protective stop 1.0% below `P_D` | **kept as a modeling assumption** (owner, 2026-12-04) |
| O3 | Exit at the 15:59 bar open | **kept as a modeling assumption** (owner, 2026-12-04) |
| O4 | Build and run the counts-only check exactly as section 9, once | **approved** (owner, 2026-12-04) |
| O5 | Underpowered backtest | **deferred** (owner, 2026-12-04): no backtest if below the section 6 floor; the check never starts one |
| O6 | Any development backtest | not requested: needs its own approval after the check |

Not covered by any decision here: validation or final data, paper or live orders, changes to costs or risk limits.

## 11. Output for the Strategy Test Bench (after approval and a run)

Journal at `results/research/historical/<run>/spy_prior_day_decline_journal.csv`, one row per session, append-only,
columns read by `trading/dashboard/test_bench.py` plus: `session_date`, `decision` (`enter` or a skip reason),
`signal_value`, `signal_bars` (`d-1`, `d-2`), `decision_utc`, `decision_et`, `fill_utc`, `fill_et`, `signal_direction`,
`shares`, `entry_reference` and `exit_reference` (pre-cost), modeled entry and exit fills, `exit_reason`,
`half_spread_cost`, `slippage_cost`, `fee_cost`, `modeled_costs`, `gross_pnl`, `net_pnl`, `entry_exposure` (shares x entry fill), `net_per_dollar`, `arm` (S, A or N).
Provenance file: data paths and SHA-256, retrieval time, feed `sip`, adjustment `all`, cost model, spec hash, code
commit. Labelled: development-period simulation on reused data; not a broker result; not a holdout test.
