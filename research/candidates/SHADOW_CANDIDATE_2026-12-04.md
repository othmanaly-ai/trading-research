# Most testable strategy candidate for shadow observation (2026-12-04, records only)

Built from existing records. No data was read, no outcome computed, holdout untouched, no locked file edited.

## Answer: SPY prior-day decline (experiment 003). Testable in principle, blocked today

| Candidate | State (record) | Testable with our data? |
|---|---|---|
| 001 intraday momentum | FAILED (development) | no: failed |
| 002 opening-range breakout | FAILED (development) | no: failed |
| sector relative strength | NOT_ESTABLISHED_COST, feed agreement UNDETERMINED (Stage A) | no: closed, and Alpaca returned no IEX bars for five of six sampled sector-ETF dates |
| gap-down opening | DEFERRED_DATA_SEMANTICS | no: downloads blocked until Alpaca answers the semantics questions |
| pre-holiday session | REJECTED | no |
| literature review | no candidate brought forward | no |
| **003 SPY prior-day decline** | **DEFERRED_UNDERPOWERED** (stays deferred): spec v1.0 locked; counts A2-A4 pass; A5: 134 eligible signals against the 314-signal floor | **only one with a locked spec, local SIP data (daily + 1-minute, 2016-2021) and a completed counts check** |

Rule (locked spec): SPY prior session closed at least 1.00% below the session before; long at the 10:01 open; stop 1%;
exit at the scheduled 15:59 bar open; owner risk baseline; costs visible at base/stress/severe.

It is the most testable because nothing else is testable with the data we hold. It still has no evidence of an edge:
its return test has never been run.

## Missing evidence, in the order it blocks

1. **Sample size (A5).** 134 eligible signals against the locked rule's 314-signal floor (sd 0.8%, rho 0.2, 46 signal
   months, DE 1.383). 003 stays **deferred: underpowered**.
   At about 22 signals a year (134 over 6 years), roughly 8 more years of comparable data would be needed (rough
   arithmetic: month clustering would change it). The holdout years cannot be used for development. The project's
   Alpaca history starts 2016-01-04; whether earlier SPY 1-minute SIP data exists from Alpaca or another provider is
   **unverified**. Any extension needs a new spec version (v1.0 fixes the period) and an owner decision on source and
   cost.
2. **Contamination.** 2016-2021 was already used by 001 and 002 for related morning and late-day ideas (spec A1, roadmap
   section F step 5). Earlier data would also reduce this; there is no statistical fix for it.
3. **Costs near the rule's own times.** The 2016-2021 spread pilot covers ordinary days only; the stress tier is
   mostly assumed slippage.
   - The approved quote study (Q3, plan at 9554d6e) samples SPY quotes on IEX and SIP at **10:01**, the entry time.
   - Its **15:58** sample is only a **proxy** for the 15:59 exit (the scheduled 15:59 bar open); spreads in the final
     minute are not measured.
   - It measures quotes only: slippage stays an assumption until fills exist.
4. **Feed for live decisions.** The signal needs only prior-day SIP closes, which the free plan provides before
   10:01 despite the 15-minute delay. The entry price would come from IEX in real time.
   - The quote study's matched IEX/SIP pairs at 10:01 bear on the entry quote only.
   - **Not verified for 003: IEX bar coverage and volume.** Whether IEX has the 10:01 and 15:59 bars on signal days,
     and enough volume for the participation cap, is not measured by the quote study or any other record. The earlier
     IEX finding covers sampled dates and other symbols only.
5. **The development return test.** Never run (outcome-blind so far). It needs A5 to pass and a separate owner
   backtest decision.
6. **Held-out validation** (2022-01-03 to 2024-06-28), only with owner approval. The final period stays locked.
7. **Robustness (roadmap step 6):** neighbouring thresholds (-0.75%, -1.50% already counted), removal of the top
   trades, random-entry and always-in baselines, survival at stress costs.

## What would qualify it for shadow observation

- Steps 1-7 above, passed under rules fixed before each evaluation.
- The owner records the strategy version in `config/approved_strategies.json` (owner only). The shadow runner refuses
  every non-synthetic source until then.
- Milestone 1 (DRY_RUN) accepted.
- Pre-declared, by the owner:
  - an observation length in sessions **and** trades;
  - a tolerance rule for shadow vs backtest behaviour;
  - the data plan.
- **Observation will be slow.** At about 22 signals a year, 20 shadow trades take about a year.
- **Runner change needed.** `trading/shadow.py` feeds intraday bars only. This rule also needs the two prior
  sessions' closes at decision time, so a prior-close input must be added and tested before 003 could run in shadow.
