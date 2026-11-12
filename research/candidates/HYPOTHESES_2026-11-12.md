# Next research choice (owner decision R3): two hypotheses, PROPOSED ONLY

Written 2026-11-12. **Nothing here is approved, implemented or evaluated.** No returns were computed and no data was
retrieved for this note. Validation (2022-01-03 to 2024-06-28) and final (2024-07-01 to 2026-10-30) data stay
untouched. Experiments 001 and 002 stay closed with their conclusions. The pre-holiday candidate stays REJECTED, H4
stays NOT SUPPORTED, and the gap-down candidate stays DEFERRED_DATA_SEMANTICS.

Sources used: `research/EXPLORATION_LOG.md`, `research/FAILURE_COMPARISON_001_002.md`, `research/NEXT_HYPOTHESES.md`,
`research/candidates/pre_holiday_session/PROPOSAL.md`, `research/candidates/REVIEW_2026-11-11_pre_holiday.md`.

## What the evidence says before proposing anything

- **The cost wall.** One SPY round trip costs 2.3 bp (base), 6.6 bp (stress) and 9.6 bp (severe) in
  `trading/costs.py`.
  - 001 earned -1.2 bp gross per trade; 002 earned +2.3 bp, which is exactly the base cost.
  - Any one-trade-a-day rule needs an expected gross move well above the stress cost.
- **Used-up development data (`EXPLORATION_LOG.md`).** Already examined on 2016-2021 SPY:
  - late-day rules;
  - morning-range and breakout rules;
  - "buy after down mornings".
  - A new rule from those families would be weak evidence.
- **Already considered:**
  - FOMC-day drift (H1, 2026-11-11): rejected, because the published evidence says it disappeared after 2015, which is
    our development window.
  - Pre-holiday (H2): rejected by the owner.
  - Sector-ETF relative strength (H3): deferred because of unmeasured ETF costs and many design choices.
  - Intraday continuation (H4): not supported by the primary papers.

**Honest conclusion: current evidence supports no strong candidate.** The two below are the most testable ideas that
remain materially different from the failures. Neither has supporting evidence in our own data.

## Option 1: sector-ETF intraday relative strength (a tightened version of the deferred H3)

| | |
|---|---|
| **Economic rationale (external, unverified)** | Order flow and news may spread across sectors over hours. A sector that leads in the first half hour may keep leading for the rest of the day, relative to the market. No published test of this exact rule was found (2026-11-11 search). |
| **Required data** | 1-minute SIP bars, adjustment `raw`, for the nine original Select Sector SPDR ETFs: XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY. Development period 2016-2021 only. XLRE and XLC are excluded because they did not exist for the whole period. Plus quoted spreads for each ETF at 10:00 and 15:59. **We have none of it.** Only SPY is stored, and only SPY spreads were sampled. |
| **Exact rules (draft, fixed now, not to be tuned)** | At 10:00 ET, rank the nine ETFs by return from the 09:30 bar's open to the 09:59 bar's close; a full 30 bars is required for every ETF, or there is no trade that day. Buy the top-ranked ETF at the 10:01 bar's open. Sell at the 15:59 bar's close (C - 1 on early-close days). No stop beyond the existing risk halts. One trade per session. Long-only. Sizing and halts as `OWNER_BASELINE_2026_11_03`. |
| **Why it differs from the failures** | Cross-sectional (which sector, relative to the others), not time-series (whether SPY goes up). No SPY entry rule. Not a breakout and not a late-day rule. |
| **Likely failure conditions** | Sector leadership reverses within the day (mean reversion). The edge is smaller than ETF spreads, which are wider than SPY's for XLB, XLU and XLP. Rank 1 often goes to the most volatile sector, so results can be driven by a few days. |
| **Cost sensitivity** | **High.** It trades every session (about 1,500 round trips), and per-ETF spreads are unmeasured. The test should not run until those spreads are measured. |
| **Baselines (predefined)** | (a) SPY over the same window (10:01 to 15:59), with the same sizing. (b) A uniformly random ETF of the nine each day: 10,000 runs. (c) The bottom-ranked ETF (it should do worse if the idea is right). |
| **Rejection criteria (predefined)** | Rejected if any holds on development data: net after base costs ≤ 0; stress net < 0; mean daily excess over SPY ≤ 0; below the 95th percentile of baseline (b); not positive without the 10 best trades; any neighbour flips sign (ranking window 15 or 45 minutes; top-2 equal weight); drawdown > 3%. |
| **Power** | About 1,500 trades. Assuming a 0.6-1.0% standard deviation of the excess return, the test detects roughly 4-6 bp per trade (80% power, one-sided 5%: 2.49 × sd / √1500). The standard deviation is an assumption, not measured. |
| **Prior exploration and selection bias** | None on the ETFs: no ETF data has ever been retrieved. The 10:00 decision time is close to the morning-range family already examined on SPY, which is a weak link. The idea was chosen after two time-series failures, which is a selection effect to state in any spec. |

## Option 2: SPY overnight return (close to next open), requires a scope change

| | |
|---|---|
| **Economic rationale (published)** | Several studies find that most of the US equity index return accrued overnight rather than during trading hours. The project's review (`REVIEW_2026-11-11_pre_holiday.md`) cites the New York Fed's "The Overnight Drift" (Staff Report 917, S&P 500 futures 1998-2020), which also states its own overnight-drift strategy "is not profitable in practice" after transaction costs. |
| **Required data** | SPY 1-minute bars 2016-2021 (stored: the 15:59 close and the 09:30 open). The official closing and opening auction prices are **not** stored, and the 1-minute bars approximate them. |
| **Exact rules (draft)** | Buy at the 15:59 bar's close. Sell at the next session's 09:30 bar's open. Every session. Long-only. Sizing per `OWNER_BASELINE_2026_11_03`. |
| **Why it differs from the failures** | It holds outside regular hours, while every failed rule was intraday. |
| **Scope conflict (decisive)** | The project is a **day-trading** system: specs 001 and 002 and the risk baseline forbid voluntary overnight holds. Adopting this would change the project's purpose, overnight-gap risk and the risk limits. That is a large owner decision, not a research tweak. |
| **Likely failure conditions** | Costs. One round trip per day against a small average overnight move; the published source already says it fails after costs. Gap risk on news nights. |
| **Cost sensitivity** | **Very high:** about 1,500 round trips. |
| **Baselines** | Buy-and-hold SPY; the intraday-only complement (open to close); no trade. |
| **Rejection criteria** | The same structure as Option 1, plus: stress net < 0 rejects outright. |
| **Prior exploration and selection bias** | 001's signal included the overnight gap, and its results were seen, though never split into the overnight part. The published finding is well known, so this is a test of a known anomaly, not new evidence. |

## Recommendation

**Neither should be evaluated yet. Approve the cost measurement first.**
- **Option 1** is the more testable, in-scope candidate. But its result would be decided by ETF spreads nobody has
  measured, and it needs new development-period data downloads. Testing it now would mostly test the cost assumption.
- **Option 2** has the best published evidence that the pattern exists. But that same evidence says it does not survive
  costs, and it conflicts with the project's day-trading scope and risk rules.
- **Missing evidence that would change this:**
  - measured quoted spreads at the decision minutes for SPY and the nine ETFs (the pre-registered measurement already
    recommended in `FAILURE_COMPARISON_001_002.md`, still awaiting your approval);
  - written answers to the Alpaca quote questions;
  - a minimum-edge rule: an expected gross effect that clears the stress cost with margin, fixed before any data is
    seen.

**Your choice (R3):**
- (a) approve the spread-measurement pre-registration and the minimum-edge rule (recommended);
- (b) ask for a full SPEC.md for Option 1, still to be approved before any download;
- (c) take Option 2 forward as a scope-change proposal;
- (d) none.

No hypothesis is implemented or evaluated until you select one and approve its locked specification.
