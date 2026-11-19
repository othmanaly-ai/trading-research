# Sector-ETF intraday relative strength: development-research plan (PROPOSED, not approved)

> **Superseded in part (2026-11-18):** after the owner's review, sections 4-8 are replaced where they differ by
> `STAGE_A_PROPOSAL.md`. That file covers:
> - the cost-input separation;
> - the carried-forward quote limitations;
> - the gate, with no silent universe change;
> - the hypothesis audit and the bootstrap design;
> - executable fill assumptions;
> - SIP and IEX signal bars for the leader comparison.
>
> In particular, the "remove ETFs that fail the gate" rule in section 4 is **withdrawn**.

Written 2026-11-18. **Status: a plan for the owner's review.** Nothing is approved, implemented, downloaded or
evaluated. No price, quote or return data was read to write it. Validation (2022-01-03 to 2024-06-28) and final
(2024-07-01 to 2026-10-30) data stay untouched. Experiments 001 and 002 stay closed; the pre-holiday candidate stays
REJECTED; the gap-down candidate stays DEFERRED_DATA_SEMANTICS. This plan is the "Option 1" of
`research/candidates/HYPOTHESES_2026-11-12.md`, made exact, with a cost gate placed before any bar download.

## 0. Honest starting point

**Current evidence supports no strong candidate.** Our own data contains no evidence for this rule: no sector-ETF data
has ever been retrieved. It is chosen because it is the most testable in-scope idea that is materially different from
the two failures, and because its main risk (costs) can be measured cheaply **before** any return is seen. It is a
test, not a belief.

## 1. Rationale, evidence, and why it differs

| | |
|---|---|
| **Economic rationale (unverified)** | Information and order flow may reach sectors at different speeds. A sector that leads the others in the first half hour may keep leading, relative to them, for the rest of the day. Longer-horizon industry momentum is a known published finding; **no published test of this exact intraday rule was found** (search of 2026-11-11). The intraday version is a hypothesis, not established. |
| **Supporting evidence today** | None in our data. External: only the longer-horizon analogue. |
| **Difference from 001 and 002** | Both asked "will SPY go up?" (time-series, one instrument). This asks "which sector beats the others?" (cross-sectional). It holds no SPY entry rule, is not a breakout, and is not a last-30-minutes rule. Its main test statistic is excess over the equal-weighted nine sectors, so a falling market does not by itself fail it or pass it. |
| **Weak links to prior exploration** | The 10:00 decision time is near the morning-range family examined on SPY (002). The idea was chosen after two time-series failures (a selection effect). SPY's own development returns have been seen; the nine ETFs' have not. |

## 2. Exact rule (fixed now; not tuned on any data)

- **Universe:** XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY (the nine original Select Sector SPDR ETFs; all traded
  through 2016-2021). XLRE and XLC are excluded (incomplete history). The universe can only **shrink**, and only by
  the cost gate in section 4, before any bar is downloaded.
- **Signal (at 10:00:00 ET):** for each ETF, r = close of the 09:59 bar / open of the 09:30 bar - 1, using SIP
  1-minute bars. An ETF without all 30 bars (09:30-09:59) has no rank; if fewer than 9 (or the gated universe) are
  ranked, **no trade that day**.
- **Entry:** buy the top-ranked ETF at the open of the 10:01 bar. If that ETF has no 10:01 bar, use the first bar
  open from 10:02 to 10:05; otherwise **no trade** (counted as "skipped: no print").
- **Protective stop:** 1.0% below the modeled entry fill, active from the entry minute. A bar whose low is at or below
  the stop exits at the stop, or at the bar's open if it opened below the stop (gap through). *Change from the
  2026-11-12 draft, disclosed:* the draft had no stop. A stop is needed because the paper system's execution policy
  requires protection after every fill, and because a risk per trade is undefined without one. 1.0% is chosen from
  the risk budget (section 3), not from data.
- **Exit:** the close of the 15:59 bar (C - 1 on early-close days). If missing, the last bar close from 15:50; if
  none, the trade is **AMBIGUOUS** (section 5).
- **One trade per session, long-only, no re-entry.** Holidays and early closes from the XNYS calendar.

## 3. Sizing and risk (owner baseline, unchanged)

`OWNER_BASELINE_2026_11_03`: $100,000 start; 0.10% risk per trade including modeled costs; 5% notional per position;
10% gross; 2 positions; 0.50% daily loss; 3% drawdown halt; no leverage; participation at most 1% of median minute
volume. With a 1.0% stop, 5% notional ($5,000) risks about $50 plus costs, inside the $100 risk budget, so the
**notional cap binds**: shares = floor(min(5% of equity, 1% of median minute volume × price) / entry price).

## 4. Costs, and the cost gate BEFORE any bar download

**Model (unchanged, `trading/costs.py`):** round trip 2.3 bp (base), 6.6 bp (stress), 9.6 bp (severe). The spread part
is measured for SPY only (0.12-0.25 bp per side on 6 calm days; `feasibility/spread_measurement/FINDINGS_pilot.md`).
Sector ETFs trade far less than SPY, so their spreads are expected to be wider. **That is unmeasured and decisive.**

**Stage A: ETF spread measurement (quotes only; no returns).**
- Same method, statistics and labels as the SPY pilot (time-weighted, `?` condition labelled, locked/crossed
  excluded from the headline, "Alpaca SIP quote, construction undocumented", provisional).
- 9 ETFs × the same 6 pilot dates × 2 windows: E (10:00:00-10:03:00, entry) and X (15:57:00-16:00:00, exit) = 108
  date-windows.
- Caps: 600 requests and 100 MB, with the pilot's per-window page caps. A cap hit means INCOMPLETE COVERAGE for that
  window, never padding.
- **Gate (fixed now):** per ETF, the measured stress round trip = 2 × (max(measured mean half-spread over its E and X
  windows, model stress half-spread 1.0 bp) + 2.0 bp stress slippage) + 0.6 bp fee.
  - An ETF whose measured stress round trip exceeds **10.0 bp**, or with fewer than 10 of 12 windows measured, is
    removed from the universe.
  - If fewer than **7** ETFs remain, **the plan stops**: the candidate is closed as COST-INFEASIBLE, without any bar
    download or return.
- **Cost used in evaluation:** each ETF's own measured spread replaces the model half-spread where it is higher, at
  every level (never where it is lower: the model stays conservative). Slippage and fees stay model assumptions,
  labelled as such.

## 5. Ambiguous fills

| Case | Treatment |
|---|---|
| No entry print 10:01-10:05 | no trade; counted |
| Entry share count > 1% of the entry bar's volume | AMBIGUOUS (size may not have filled) |
| Stop and exit in the same bar | stop first (worse case) |
| No exit bar from 15:50 | AMBIGUOUS: last available close, severe cost |
| Halt or missing ranking bar | no trade that day |

Ambiguous trades are kept in the results and also reported separately. **More than 5% of trades AMBIGUOUS rejects
the run** (the data cannot carry the conclusion).

## 6. Information available at each decision time

| Time (ET) | Known in research (SIP) | Known live on the free plan | Gap |
|---|---|---|---|
| 09:30-09:59 | the 30 SIP bars per ETF | **IEX bars only, in real time**; SIP is delayed 15 minutes | Live ranking must use IEX (one exchange, partial volume, missing minutes) |
| 10:00:00 | complete ranks | IEX ranks; the 09:59 bar is final only after 10:00:00 | Ranks may differ between SIP and IEX |
| 10:01 entry | bar open (modeled fill) | a live quote and a real order | quotes vs modeled fill |
| 15:59 exit | bar close | live quote and order | same |

**Implementability check (no outcome returns used):** for the 6 pilot dates, also fetch IEX 1-minute bars
09:30-10:00 for the 9 ETFs (cap 60 requests, 10 MB; if IEX history is unavailable for a date, that date is reported as
unavailable, not padded). Report how often the IEX top rank equals the SIP top rank. If it agrees on fewer than 4 of
the measurable dates, the rule cannot be run live as specified: the result stays research-only and is not carried to
paper. A later, larger agreement check would come from the read-only monitoring worker (an owner decision to add
symbols), not from history.

## 7. Data required, availability and bounds

| Stage | What | Tool (existing) | Requests | Size | Cost |
|---|---|---|---|---|---|
| A | ETF quotes, 108 windows | `trading.spread_measurement` (new stratum, small code change) | ≤ 600 | ≤ 100 MB | $0 (free plan; data older than 15 minutes) |
| A' | IEX bars, 6 dates, 09:30-10:00 | read-only client | ≤ 60 | ≤ 10 MB | $0 |
| B (only if A passes) | SIP 1-minute and daily bars, 2016-01-04 to 2021-12-31, `adjustment=all` (as SPY's store), for the gated ETFs | `python -m trading.history --symbol <ETF> --start 2016-01-04 --end 2021-12-31 --feed sip --adjustment all` | ≈ 150 per ETF (SPY used 147); cap **1,500** for all | ≈ 130 MB per ETF (SPY: 127 MB); cap **1.3 GB** | $0 |

- The history tool refuses validation and final dates by itself; nothing is passed to include them.
- **OneDrive:** 1.3 GB under `data/history` would sync and could become online-only again. Stage B is best run after
  the folder move (O3), or the owner accepts the sync.
- Every fetch writes its manifest (provenance) and is listed in `research/EXPLORATION_LOG.md` before any analysis.

## 8. Evaluation design (development 2016-2021 only; run once)

**Primary metric:** net return after costs at base, per trade and in total, with its excess over the equal-weighted
nine ETFs over the same 10:01-15:59 window.

**Predefined baselines:**
1. The equal-weighted gated universe, same window (the cross-sectional null).
2. A uniformly random ETF each day, same sizing and costs: 10,000 runs (seed fixed in the SPEC).
3. The bottom-ranked ETF (it should do worse if the idea is right).
4. SPY, same window (information only; not a pass criterion).

**Predeclared variants (the whole budget, all reported):** the primary; ranking windows of 15 and 45 minutes
(entry one minute after the window); top-2 equal weight. Four configurations; no others will be run.

**Multiple testing and prior exploration:** this would be the third hypothesis evaluated on the 2016-2021 development
period. The required one-sided level is 5% / 3 ≈ 1.67%. So the random-ETF baseline percentile must be at least
**98.4**, and the block-bootstrap (20-day blocks) one-sided p-value of the mean daily excess must be below 0.0167.

**Power (planning arithmetic, assumptions stated):** about 1,500 trades. With a per-trade standard deviation of the
excess of 0.6-1.0% (assumed, not measured) and α = 1.67%, the detectable mean is about 4.6-7.7 bp per trade
(2.97 × σ / √1500) before dependence. Anything smaller would not be found. That is stated before the data is seen.

**Rejection criteria (any one rejects; fixed now):**
- R1 net at base ≤ 0, or R2 net at stress < 0 (with measured ETF spreads);
- R3 mean daily excess over baseline 1 ≤ 0, or its bootstrap p ≥ 0.0167;
- R4 below the 98.4th percentile of baseline 2;
- R5 top-ranked minus bottom-ranked mean ≤ 0;
- R6 net at base ≤ 0 without the 10 best trades;
- R7 any of the three variants with net at base ≤ 0 (a sign flip);
- R8 positive in fewer than 4 of the 6 years;
- R9 drawdown halt (3%) reached at base;
- R10 more than 5% AMBIGUOUS trades;
- R11 (implementability) IEX/SIP top-rank agreement below 4 measurable dates. This does not reject the research
  result, but blocks carrying it to paper.

**What a pass would and would not mean:** a pass permits asking the owner for one locked validation-period run
(2022-01-03 to 2024-06-28), never the final period. It is not evidence of profit. Paper trading would be a further
decision after validation, and would test mechanics and live costs, not profitability.

**What would disprove the idea:** R3-R5 (no cross-sectional persistence: leaders do not keep leading), R1/R2 (any
persistence is smaller than costs), R7/R8 (the result depends on one setting or one period).

## 9. Stages and approvals

| # | Step | Needs | Output |
|---|---|---|---|
| 1 | Approve this plan as the basis for `SPEC.md` | owner | the SPEC and an experiment lock committed before any request |
| 2 | Stage A and A' (quotes, IEX bars) | owner go-ahead after reviewing the committed SPEC | `FINDINGS_etf_spreads.md`, gate verdict |
| 3 | Stage B (bars), only if the gate passes | owner go-ahead | manifests; exploration-log entries |
| 4 | One locked development evaluation | owner go-ahead | results, all variants and baselines, verdict |

Nothing in this plan changes `trading/costs.py`, the risk limits, the dry-run code or its fingerprint, or any
closed verdict.
