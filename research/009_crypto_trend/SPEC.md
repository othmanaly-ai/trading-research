# Experiment 009 (DRAFT r1, for owner approval): hold $10 of Bitcoin only while its weekly trend is up

Status: **DRAFT. Nothing has been fetched, counted or scored.** It needs two owner decisions before anything else:
- **D1:** multi-day holds (this is not day trading). **APPROVED by the owner, 2026-12-12** (see section 7).
- **D2:** which crypto dates count as development, because Alpaca's crypto history starts on 2021-01-01. **DECIDED 2026-12-12: forward shadow record** (see section 7).

Risk level: **higher**.
- Bitcoin can fall 10-20 % in a week and more than 50 % in a year.
- On $10, the stop below limits a normal loss to about $1.50 plus fees, but a weekend gap or exchange outage can lose
  more.

## 0. The question in one line

Does holding $10 of BTC/USD only in weeks after an up week, and sitting in cash otherwise, beat holding cash after
Alpaca's crypto fees, while losing less than simply holding Bitcoin through falls?

## 1. Why this deserves a test, and why it may not hold

**For:**
- Liu and Tsyvinski (*Review of Financial Studies*, 2021, "Risks and Returns of Cryptocurrency") report time-series
  momentum in Bitcoin: weekly returns predict the following weeks' returns.
- A weekly hold makes the typical move (about 10 % a week) large compared with the round-trip cost (about 0.6 %). A
  $10 intraday stock trade has the opposite problem.

**Against:**
- The published sample ends before 2021, and crypto has changed: ETFs, larger institutions.
- Alpaca's crypto data here starts in 2021, one bull year. Any long rule looks good in 2021.
- Spreads cannot be measured historically (the 2026-12-09 probe found no historical crypto quotes).

**Why Bitcoin and not "the best coin":**
- BTC/USD is the largest and most liquid pair on Alpaca. It is chosen by that rule, not by returns.
- Picking the coin that did best would select on the outcome, which is the classic way backtests mislead.

## 2. Costs per $10 round trip (Alpaca crypto fees, lowest tier, read 2026-12-09)

| Case | Fee per side | Spread and slippage per side | Round trip | Break-even per trade |
|---|---|---|---|---|
| Documented | 0.25 % taker | 0.05 % (assumed, cannot be measured historically) | 0.60 % | **60 bp** |
| Conservative (decides A3) | 0.25 % taker | 0.15 % (assumed) | 0.80 % | **80 bp** |

- Fees are charged in the asset received: in BTC on the buy and in USD on the sell. The quantity bought is net of that
  fee.
- Limit (maker, 0.15 %) orders are **not** assumed. Whether they fill is uncertain, and assuming cheaper fills would
  flatter the rule.

## 3. Rule (one configuration; no variants)

- **Clock:** weekly, at Monday 00:00 UTC. The decision uses only daily bars that closed before that time.
- **Signal:** `w` = BTC/USD return over the last 7 completed daily bars (close to close).
  - If `w > 0`, be **in**: hold $10 of BTC.
  - If `w <= 0`, be **out**: hold cash.
- **Entry:** when switching from out to in, a market buy of $10 including the fee, at the Monday 00:00 open (the
  first price after the decision). The modeled fill is the open price plus slippage.
- **Hold:** while the signal stays positive, keep the position. No fee is paid to roll it over.
- **Exit:** sell at the open of the first Monday whose signal is `<= 0`.
- **Protective stop:** 15 % below the entry price, checked on hourly bars.
  - If the stop is hit, sell at the stop, or at the bar's open if it opens below the stop (a gap).
  - Stay out until the next Monday decision.
  - **Note:** the stop is not part of the published rule. It is added as a risk limit and is fixed here, never tuned.
- **Missing data:** if a week has no daily bar for 2 or more of its 7 days, that Monday's decision is "out".
  - A held position with no price for a stop check is valued at the next available price, and the gap is reported.
  - **Unresolved:** a held position that cannot be valued at the end of the period counts as **-$10.00** in the
    verdict.

### Worked example (made-up prices, documented costs)

- **Monday 1:** last 7 days +6 % → in. Buy $10 at $40,000 + 0.05 %: 10 / 40,020 = 0.00024988 BTC, minus the 0.25 % fee = 0.00024925 BTC.
- **Monday 2:** last 7 days +3 % → stay in, nothing paid.
- **Monday 3:** last 7 days -2 % → sell at $43,000 - 0.05 % = $42,978.50.
- **Result:** 0.00024925 x 42,978.50 = $10.712, minus 0.25 % = $10.686. **Net +$0.69** (+6.9 %).
- **If a stop had fired:** it would sell near $34,000. Net about -$1.54.

## 4. Benchmark and the main comparison (fixed in advance)

The unit is the week. Every week counts: weeks out count as $0, so sitting out more cannot flatter the rule.

**Benchmarks:**
- **Cash** = $0.
- **Buy and hold** = $10 of BTC bought at the first Monday and held, with the same costs.

**Gates:**
- **A2:** mean weekly net > $0 at documented costs. The one-sided 95 % lower bound from a 4-week block bootstrap
  (10,000 resamples) must be > $0.
- **A3:** total net >= $0 at conservative costs.
- **A4:** the best 3 weeks give < 50 % of the net, and no single calendar quarter gives more than 40 %.
- **A5 (risk):** the rule's worst peak-to-trough drop must be smaller than buy-and-hold's over the same weeks.
- **A0 (power, before any scoring):** the period must contain enough weeks to detect a +1.5 % weekly net edge at 80 %
  power.
  - Assuming a 10 % weekly standard deviation and a design effect of 1.2, that is about **330 weeks** (about 6.3
    years).
  - **2021 alone has 52 weeks: far short.** This is stated now, before any count.

## 5. The honest sample problem, and the options (owner decision D2)

| Option | Weeks | Detectable weekly net edge | Catch |
|---|---|---|---|
| 2021 only (current development) | 52 | about 3.8 % | One bull year; cannot answer the question |
| Reassign 2021 to 2024-06-28 as crypto development (crypto has no validation data otherwise) | about 182 | about 2.0 % | Uses dates that are currently reserved for all assets; needs a new owner decision, and then nothing older is left to validate on |
| **Forward shadow record from 2026-12 (no orders)** | grows by 52 a year | 3.8 % after 1 year, 2.7 % after 2 | Slow, but it is the only test on truly unseen data |

**Recommended order:** start the forward shadow record now (it costs nothing and places no orders), and decide D2
separately.

## 6. What a future paper trial must prove

- A $10 market buy of BTC/USD, including the fee, at the decision time.
- The fee is charged in BTC, so the position is slightly smaller than $10 buys.
- A stop order for exactly the held quantity.
- The weekly exit sells the full quantity, leaving at most dust.
- The account ends flat in USD, and the fees charged match the model.

The existing BTC/USD paper mechanics sessions (`market_paper`) cover these order types but not this rule.

## 7. Owner decisions needed

- **D1:** allow multi-day crypto holds. **APPROVED by the owner on 2026-12-12** ("Yes, approve D1", in chat). It allows
  multi-day BTC/USD holds for this experiment's research only. It approves nothing else: not this spec (O1), not a
  development period (D2), no data fetch, no run, and no paper or live order.
- **D2:** choose the crypto development period (section 5). **DECIDED on 2026-12-12: forward shadow record from 2026-12.**
  The owner said "whatever is the best", so the spec's recommended option was taken. It is also the most conservative one:
  reserved dates stay sealed, and no orders are placed. The older-data question (2021 to 2024-06-28) is left undecided, not
  rejected. The shadow record starts only after O1 locks this spec. Each Monday it records the rule's in/out decision and
  the modeled result from completed daily bars, and it fetches no dates on or before 2026-10-30.
- **O1:** approve this spec.
- **O2:** approve A0, the counts and power check, once.
- **O3:** only if A0 passes, approve one scoring run.

The registry and orders stay outside all of these.
