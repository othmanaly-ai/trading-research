# Experiment 005: development result (FAILED_DEVELOPMENT, closed)

One scoring run under O4, 2026-12-12, spec SHA-256 `6b7197f3…` (lock checked), adjusted SIP prices (`D_PRICES.json`),
2016-01-04 to 2021-12-31 only. Validation and final data were never read. No order was placed. Machine record:
`results/experiment_005/replay.json` (git-ignored); code `trading/experiment_005.py` (interpretations in its docstring).

| Rule | Value | Needed | Result |
|---|---|---|---|
| A0 sample | 102 fills in the replay (A0 bounds 91-188) | >= 60 | pass |
| A1 premise | median move 89.2 bp | >= 66 bp | pass |
| A2 net, documented | **-$1.37** over 102 trades (mean -$0.0134) | > $0 | **FAIL** |
| A3 net, conservative | **-$3.42** | >= $0 | **FAIL** |
| A4 streak | 3 of 6 years positive (2016 +$0.01, 2017 +$0.57, 2018 -$1.66, 2019 -$0.60, 2020 -$0.48, 2021 +$0.79) | >= 4 years, best 3 < 50 % of a positive net | **FAIL** |
| A5 benchmark | mean -$0.0134 vs SPY-every-day -$0.0167 (1,022 trades) | above | pass |
| A6 exits | 1 unresolved (QQQ entered 2021-12-31, hold ran past the data) = 1.0 % | <= 5 % | pass |

Exits (documented): 78 early, 12 time, 6 stop, 5 gap, 1 unresolved. 63 of 102 trades were winners, but the average
before fees was only about +$0.0066 per $10 (about 7 bp), against the $0.02 fee. The same failure as 004 and 006:
the moves are real but too small for a fixed-cent fee on $10. Adjusted prices favoured the rule slightly; it failed
anyway.

**Closed.** Spec section 4: no tuning, no neighbouring parameter, no second variant.
