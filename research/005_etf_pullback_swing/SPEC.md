# Experiment 005 (DRAFT r1): buy a pullback in a broad-market ETF, hold up to 5 sessions, $10 per trade

Spec version: **DRAFT r1, 2026-12-08. NOT APPROVED. Nothing under this spec has been coded or run, and no data has
been read for it.** Experiment 004 stays closed (FAILED_DEVELOPMENT 2026-12-08) and is not reused or re-tuned here.

## 0. The question in one line

At a fixed $10 per trade, does buying a short pullback in an uptrending broad-market ETF, and holding it for up to
five sessions, produce moves large enough to beat the roughly fixed $0.02 cost of a $10 round trip?

## 1. Why this shape, and why not another intraday rule

- **Costs at $10 are fixed in cents, not in percent.** Fees round up to whole cents: about $0.02 (20 bp) per round
  trip whatever the holding time, plus about 2 bp modeled spread and slippage (section 2). A trade needs a typical move
  several times 22 bp to have room for an edge.
- **Intraday moves were too small.** Our own tests: 002 (SPY opening-range breakout) found +2.3 bp before costs; 004
  (high-range stocks, built for $10) netted +$2.58 over 581 fills on documented costs and -$10.86 on conservative
  costs, carried by 3 trades. No intraday rule we tested came near 22 bp per trade.
- **A few-day hold has larger moves for the same fixed fee.** A broad ETF's typical 1-5 day move is a multiple of its
  typical intraday move, while the $0.02 does not grow with time. This is the only lever that changes the cost ratio
  without changing the cap.
- **Why a pullback in an uptrend (external, not our data):** short-term reversal in broad indexes after a few down
  days, filtered by a long-term uptrend, is widely published (practitioner literature, 1990s-2010s). Published
  results are pre-cost, mostly close-to-close, and the effect is reported to have weakened. **Honest prior: weak.**
- **What this is not:** day trading. It holds overnight and over weekends, which the project has avoided so far
  (owner decision O1 below). Gap risk is real: a stop cannot protect against an overnight gap.

## 2. What it costs to trade (per round trip of $10)

Same schedule and cases as 004 section 2 (Alpaca fee schedule read 2026-12-07; spread and slippage MODELED):

| Cost | Documented case (decides) | Conservative case (must also survive, rule A3) |
|---|---|---|
| Fees (SEC and CAT, each rounded up to a cent; TAF in conservative) | **$0.02 (20 bp)** | **$0.04 (40 bp)** |
| Spread and slippage per side (`c`) | 1 bp | 3 bp |
| **Break-even move** | **about 22 bp** | **about 46 bp** |

Buy and sell fall on different days, so each fee is rounded separately in both cases. No financing cost (cash only,
no leverage). Prices are **raw (unadjusted)**: an ex-dividend drop during a hold counts as a loss and no dividend is
credited, which biases results against the rule (stated, not corrected).

## 3. Rule (one primary configuration, no variants)

### 3.1 Data and clock
- Stored SIP bars in `data/history/<SYM>/sip/all/` (daily.csv and minute bars), development period 2016-01-04 to
  2021-12-31 only. XNYS calendar; early closes respected (exit at the last regular minute instead of 15:55).
- Validation (2022-01-03 to 2024-06-28) and final (2024-07-01 to 2026-10-30) stay locked (`trading/experiment.py`
  `PERIODS`). This spec does not request them.

### 3.2 Universe (fixed now)
SPY, QQQ, IWM, DIA. Liquid broad-market ETFs with stored data; no stock-specific news risk.

### 3.3 Signal (known at the close of session t, from completed daily bars)
An ETF signals on session t when both hold:
1. **Pullback:** three consecutive lower closes: close(t) < close(t-1) < close(t-2) < close(t-3).
2. **Uptrend:** close(t) > its 200-session simple average of closes (sessions t-199..t; needs 200 prior sessions, so
   the first signals can occur in late 2016).

If several ETFs signal, take the one with the largest 3-session decline close(t)/close(t-3) - 1; ties by the fixed
order SPY, QQQ, IWM, DIA. **One position at a time:** while a position is open (or its exit is unresolved), new
signals are ignored, not queued.

### 3.4 Entry (session t+1, by the clock)
- Limit price `L` = close of the 09:59 minute bar times (1 + `c`), rounded up to a cent.
- Filled if any minute bar from 10:00 through 10:09 has low <= `L`; fill price `L`. Not filled by 10:10: no trade,
  and that signal is gone.
- Size fixed before the order: `q = (10.00 - F) / L`, rounded down to 9 decimals (`F` = the case's fees).

### 3.5 Stop
- Stop price `S` = `L` x 0.96 (4 % below), rounded down to a cent, active from the fill until the exit.
- During a session: the first minute bar with low <= `S` exits at `S` x (1 - `c`).
- **Gap through the stop:** if a session opens below `S`, the exit is at that session's open x (1 - `c`), not at `S`.

### 3.6 Scheduled exit
- At 15:55 on the first session (from the entry session on) whose 15:54 minute close is above the average of the
  five previous daily closes, the position sells at that 15:54 close x (1 - `c`).
- Otherwise at 15:55 on the 5th session counting the entry session as 1, at the 15:54 close x (1 - `c`).
- A missing bar needed for any exit makes the trade **unresolved** (scored as in 004: 0 bp for A1, and its worst
  observed low in the hold for A2/A3).

## 4. Abandon rules (decided before any run)

Run order: A0 first (counts only, no outcomes). If A0 passes, one development run computes the rest. **Any failure
closes the experiment as FAILED**: no tuning, no neighbouring parameter promoted, no second variant.

| Rule | Requirement | Why |
|---|---|---|
| A0 minimum sample | at least **60 fills** over 2016-2021, counted from signals, the one-slot rule and entry fills only, before any exit or result is computed; below it the experiment closes as BELOW MINIMUM SAMPLE | multi-day trades are few; fewer cannot separate an effect from noise |
| A1 premise | median absolute move from fill to exit, before costs, at least **66 bp** (3 x 22 bp) | if moves are not large, the reason for the test is false |
| A2 net, documented | aggregate net **above $0** and mean per fill above $0 | the core question |
| A3 net, conservative | aggregate net **at least $0** | an edge that vanishes under plausible costs is not usable at $10 |
| A4 not one lucky streak | best 3 trades **under 50 %** of aggregate net; net positive in **at least 4 of the 6 years** | avoids a result made by a few trades |
| A5 beats doing less | mean net per trade (documented) **above the benchmark's** (section 5) | the signal must add something beyond being long a broad ETF for a few days |
| A6 exit data | unresolved trades at most **5 %** of fills | a verdict should not rest on exits we could not price |

If every rule passes, the result is a **development pass on reused data** (2016-2021 was used by 001-004 for other
rules; this rule's outcomes were never computed). The only permitted next step is to ask the owner for one
validation run of this exact rule. **No paper or live order follows from any result of this experiment.**

## 5. The A5 benchmark
For every development session that could start a trade under 3.4 (no signal condition), enter SPY at 10:00 with the
same limit, size, stop and exit rules (3.4-3.6), one position at a time in its own book. A5 compares mean net per
trade, documented costs.

## 6. What is recorded
Signals per ETF, slot decisions, fills, exits (reason: early, time, stop, gap), gross and net per trade under both
cost cases, unresolved trades, the benchmark trades, A0-A6 values with pass or fail, `variants.csv` row through the
runner, `experiment_attempts.csv` entry. Outputs in git-ignored `results/experiment_005/`.

## 7. Worked example (made-up numbers; documented costs: `c` = 1 bp, `F` = $0.02)
- Signal: QQQ closes 398.00 < 400.10 < 401.50 < 403.00 (3-day decline -1.24 %), above its 200-day average 380.00.
  SPY also signals at -0.90 %; QQQ is taken (larger decline).
- Next session the 09:59 close is 397.50: `L` = 397.50 x 1.0001 = 397.53975, rounded up to 397.54; a 10:03 bar trades at 397.40: filled.
  `q` = 9.98 / 397.54 = 0.025104392. Stop `S` = 381.63.
- Session 3, 15:54 close 401.20, above the 5-day average 399.80: exit at 401.20 x 0.9999 = 401.16.
- Net = 0.025104392 x (401.16 - 397.54) - 0.02 = 0.0909 - 0.02 = **+$0.0709** (about +71 bp on $10).
- The same trade with a 15:54 close of 398.40 instead (exit 398.36): 0.025104392 x 0.82 - 0.02 = **+$0.0006**: a 22 bp move barely pays.

## 8. What it would need before any live use (not part of this experiment)
The live order worker (`trading/live_worker/`) manages one intraday session and exits at 15:30. A multi-day hold
needs a worker extension (a stop that persists overnight or is re-placed each morning, a restart across days, and
owner terms for gaps and weekends) and its own offline tests. That work waits for this experiment's outcome.

## 9. Owner decisions needed
- **O1:** allow overnight and weekend holds for this experiment (the project has so far been intraday only).
  **APPROVED by the owner on 2026-12-12** ("Yes, approve O1", in chat). It allows overnight and weekend holds for this
  experiment's research only. It approves nothing else: not this text (O2), no counts check (O3), no development run (O4),
  no data fetch, and no paper or live order.
- **O2:** approve this text (or change it) before any code is written. **APPROVED by the owner on 2026-12-12** ("Yes,
  approve O2", in chat), as written; locked by `SPEC_LOCK.json`.
- **O3 (pending):** after approval, allow the A0 counts-only check.
- **O4 (pending):** only if A0 passes, allow one development run.
