# Experiment 005: A0 counts-only result (PASS)

One run under O3, 2026-12-12, spec SHA-256 `6b7197f3df84d5bd30f3b57403123d0831be4ef52972fe0c23ec98f1ed90d4db`
(`SPEC_LOCK.json`, spec and data hashes checked before counting). Stored SIP bars, 2016-01-04 to 2021-12-31 only.
**Counts only: no exit, stop, profit or loss was computed.** Validation and final data were not read. No order was placed.
Machine record: `results/experiment_005/a0_counts.json` (git-ignored). Code: `trading/experiment_005.py`.

## Counts (documented case decides)

| | Value |
|---|---|
| Signal days (3.3) | 190 (SPY 14, QQQ 55, IWM 67, DIA 54) |
| Filled entries, minimum bound (every trade holds 5 sessions) | **91** |
| Filled entries, maximum bound (every trade exits on its entry session) | 188 |
| Not filled | 1 (limit not reached); 1 entry day fell after the development period |
| Minimum-bound fills by year | 2016: 4, 2017: 22, 2018: 16, 2019: 14, 2020: 12, 2021: 23 |
| Conservative case | minimum 91, maximum 189 |
| **A0 (at least 60 fills)** | **PASS**: even the minimum bound clears 60 |

The true count under the one-position rule lies between the bounds; it needs exit days, which only O4 computes.

## Open point to settle before O4 (scoring)

The locked text conflicts with itself on prices:
- Section 2 says prices are raw (unadjusted), so an ex-dividend drop counts as a loss.
- Section 3.1 names `data/history/<SYM>/sip/all/`, which is Alpaca adjustment `all` (split and dividend adjusted), the only data on disk.

A0 used the data 3.1 names; for entry fills the adjustment cancels within a day, and signals can differ only around
ex-dividend dates. For scoring it matters slightly: adjusted prices remove ex-dividend drops, which slightly favours the
rule. This needs an owner decision before O4.

**Decided 2026-12-12:** the owner chose adjusted prices ("Use adjusted prices"); see `D_PRICES.json`.
