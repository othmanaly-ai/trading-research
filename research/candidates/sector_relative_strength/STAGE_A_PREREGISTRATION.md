# Sector relative strength, Stage A (feasibility only): corrected proposal (PROPOSED, not approved)

Written 2026-11-18 after the owner's review of `PLAN.md`. It replaces PLAN.md sections 4-8 where they differ.
**Nothing here is approved.** No data was fetched, no return computed, no parameter searched, and no validation
(2022-01-03 to 2024-06-28) or final (2024-07-01 to 2026-10-30) data touched. The candidate stays **PROPOSED**.

Stage A is a **feasibility measurement**. It can show that executing the rule as specified is not supported by the
observed quoted spreads, or that it is not contradicted by them. It **cannot** show that the economic effect exists
or does not exist.

## 1. Three kinds of cost input, kept apart

| Kind | What it is | Source | Status after Stage A |
|---|---|---|---|
| **Observed spread** | time-weighted quoted half-spread per ETF in the entry and exit windows | Alpaca SIP quotes, 6 development dates | **observed**, provisional (section 2). One sample of 6 dates; a pilot, not a distribution |
| **Estimated execution cost** | slippage (0.5 / 2.0 / 2.5 bp per side) and sell fee (0.3 / 0.6 / 0.6 bp) | `trading/costs.py` model | **assumed**; quotes cannot measure slippage, and paper fills cannot establish it |
| **Stress conditions** | spreads and slippage on volatile days | none | **not measured.** The 6 dates were drawn at random (seed 20261108) and none is a known stressed session. Stage A says nothing about stress |

So the "stress" cost tier stays a model assumption. In Stage A, "stress" never labels an observed number.

## 2. Unresolved historical-quote limitations, carried forward

The questions A1-A5 (`feasibility/execution_data/ALPACA_SUPPORT_REQUEST_DRAFT.md`, unsent and unanswered) apply
unchanged:

| Limitation | Effect on Stage A | Still defensible | Not defensible |
|---|---|---|---|
| A1 timestamp clock undocumented | which quote was in force at an exact instant | time-weighted statistics over 3-minute windows, assuming clock error well under a second | any sub-second or exact-instant claim |
| A2 condition code `?` on every 2016-2020 quote sampled | firm vs non-firm quotes cannot be separated | statistics split by code, `?` labelled "condition unknown" | "all measured quotes were firm" |
| A3 NBBO construction undocumented | "consolidated best quote" unverified | label "Alpaca SIP quote, construction undocumented" | calling it the NBBO, or a verified cost input |
| A4 locked or crossed meaning | true zero or negative spreads vs artifacts | excluded from the headline; time shares reported; locked-as-zero as a sensitivity | counting locked time as free trading |
| A5 corrections and vendor changes | 2016-2021 data may differ from what was published then | label "as retrieved in 2026" | point-in-time claims |

**Most defensible output:** each ETF's spread **relative to SPY's**, measured by the same method on the same dates and
windows. Shared semantic problems affect both alike, so the comparison is sturdier than either level.

## 3. Scope (bounded)

**A1: quotes.**
- Symbols: the 9 ETFs (XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY), on the 6 existing pilot dates (2016-03-28,
  2017-01-06, 2018-06-07, 2019-01-31, 2020-01-02, 2021-04-23).
- Two windows per date:
  - **E** 10:00:00-10:03:00, covering the decision and the modelled entry;
  - **X** 15:58:00-16:00:00, covering the modelled exit.
- That makes 108 date-windows.
- Method, statistics and labels as in the SPY pilot. Per-window page cap 15.

**A2: leader comparison (signal-window bars only).**
- One multi-symbol request per date per feed (`get_bars_multi`, all 9 symbols), for 1-minute bars 09:30:00-10:00:00:
  6 dates × 2 feeds (SIP and IEX) = **12 requests**, at most 24 with pagination.
- 9 × 30 bars fits in one 10,000-bar page.
- This gives both feeds' data from the same request type, inside this scope. PLAN.md fetched only IEX here, so it
  could not compare.
- **No bar after 10:00:00 is requested**, so no outcome return can be computed from Stage A data.
- A date whose IEX bars are absent is reported **UNAVAILABLE**, not padded. Whether Alpaca serves IEX history for
  2016-2019 is not documented to us; this request will show it.

| Cap | A1 | A2 | Total |
|---|---|---|---|
| Requests | 600 | 24 | **624** |
| Storage (raw plus logs, git-ignored `data/feasibility/`) | 100 MB | 2 MB | **102 MB** |
| Money | $0 (free plan; data older than 15 minutes) | $0 | **$0** |

Expected use, from the SPY pilot's rates (134 quote pages for 60 windows of 2-16 minutes): roughly 150-400 requests
and 10-40 MB. A cap that is reached means INCOMPLETE COVERAGE for that window or date, never padding and never a retry
beyond the read-only client's bounded rate-limit handling. Only GET requests go to the data host, and nothing goes to
the paper host. Every request is counted and logged.

**Code needed before any request** (built and tested offline, reviewed, then committed with the pre-registration;
none exists yet):
1. A separate ETF stratum in `trading/spread_measurement.py`. It refuses any date other than the 6 above, any symbol
   outside the 9 (SPY is not re-fetched; its pilot values are reused for comparison), any window outside E and X, and any
   request past the caps. It runs only if the committed pre-registration's hash matches (the pilot's plan gate,
   reused).
2. A leader-comparison fetch. It refuses any end time after 10:00:00 ET, any other date, and anything other than the
   9 symbols.
3. Exploration-log entries written **before** any analysis: "Stage A: ETF quotes in E/X windows and 09:30-10:00
   signal bars on 6 development dates; no outcome returns."

## 4. The cost gate: statistic, threshold, and what each result means

**Statistic (observed part only):** for each ETF,

    S = 2 × (the largest of its 6 daily mean half-spreads, taking the E and X windows together).

The worst of the 6 days is used, not the median, because 6 dates are too few to describe the tail. S is reported next
to SPY's value from the pilot (the largest daily mean there was about 0.25 bp per side, so S about 0.5 bp).

**Threshold: S ≤ 3.0 bp for every one of the 9 ETFs, with at least 10 of its 12 windows measured.**

Why 3.0 bp, derived from the hypothesis and its implementation (planning arithmetic, not evidence):
- The rule trades once per session: about 1,500 trades in 2016-2021.
- At α = 1.67% (section 6) and 80% power, with a per-trade standard deviation of the excess return of 0.6-1.0%
  (assumed), the smallest net effect the evaluation could detect is about 4.6-7.7 bp per trade.
- To pass the stress criterion, the gross effect must exceed the total stress cost plus that detectable margin.
- Total stress cost = S + 2 × 2.0 bp (modelled slippage) + 0.6 bp (fee). At S = 3.0 bp that is 7.6 bp.
- So the rule would need a gross edge of roughly 12-15 bp per trade, every session, from one half-hour ranking.
- Beyond that level, a large evaluation would mostly test whether an implausibly large effect exists. **That
  judgement is the owner's budget decision, not a finding.** A different threshold can be chosen now, before any
  data, and never after.

**Results, labelled exactly:**

| Gate result | Condition | Meaning | Next |
|---|---|---|---|
| **NOT CONTRADICTED** | all 9 ETFs measured with S ≤ 3.0 bp | the observed spreads do not rule out executing the rule as specified. Costs are **not** shown to be acceptable: slippage and stress are unmeasured | owner decision on Stage B |
| **NOT ESTABLISHED (cost)** | any ETF with S > 3.0 bp | executing the rule **as specified** is not supported at the observed spread level. This is **not** evidence that sector leadership does not persist | section 5 |
| **UNDETERMINED** | any ETF with fewer than 10 of 12 windows measured, and no ETF above the threshold | the measurement could not decide | owner decision; no stage proceeds automatically |

## 5. If any ETF fails: no silent change of the universe

- The hypothesis is defined on all 9 ETFs: the ranking needs all 9 (a missing rank means no trade that day).
- **No symbol is removed, and the ranking universe is never changed, by the gate or by me.** Trading only the cheap
  ETFs while ranking all 9 is also a different rule, so it is not allowed either.
- The candidate is recorded as **NOT ESTABLISHED (cost), as specified**, with each ETF's S and the measured windows.
- The owner may then choose:
  - (a) close the candidate with that label;
  - (b) define a **new** hypothesis with a smaller universe, chosen by a cost rule written before any outcome is seen
    and counted as a new hypothesis in the audit (section 6);
  - (c) approve a stress-stratum or larger spread measurement first.
- Nothing proceeds without that decision.

## 6. Hypothesis and variant audit, and the multiple-testing method

**Every look at 2016-2021 development data** (from `research/EXPLORATION_LOG.md`, `variants.csv`,
`experiment_runs.csv`):

| Hypothesis | Outcome returns seen? | Configurations | Notes |
|---|---|---|---|
| 001 intraday momentum (SPY, late day) | yes | 1 primary + 4 neighbours = 5; plus a zero-cost re-run (same variant) | plus a diagnostic of last-30-minute returns by morning-return quintile (5 bins) |
| 002 opening-range breakout (SPY, morning) | yes | 4 predeclared (primary, range 15, range 45, midpoint stop) + baselines B1-B3 | |
| Trigger frequencies (breakout, gap ≤ -0.5%, range width) | **no** (counts only) | none | |
| Gap-down reversal | **no** | none | quote-semantics samples only; DEFERRED |
| Pre-holiday (H2) | **no** | none | calendar counts only; REJECTED |
| FOMC drift (H1), intraday continuation (H4), overnight drift | **no** | none | literature or scope; not pursued |
| **Sector relative strength (this)** | **no** | 4 predeclared (primary, 15-min and 45-min ranking, top-2) | no sector-ETF data ever retrieved |

**Method chosen, after the audit:**
- **Within this hypothesis: no alpha split across its 4 configurations.** It passes only if the primary passes
  **and** all 3 others are positive (an intersection-union rule), so extra configurations can only make a pass harder.
- **Across hypotheses: Bonferroni over every hypothesis whose outcome returns were evaluated on the development
  period.** That is 001 and 002, plus this one: m = 3, so α = 0.05 / 3 ≈ 0.0167, one-sided. Ideas dropped without
  seeing returns do not spend alpha. They do create a selection effect, which is disclosed: this idea was picked after
  two time-series failures.
- 001's quintile diagnostic was exploratory. This hypothesis is not derived from it (different instruments, a
  cross-sectional statistic). That is stated, not assumed away.
- Alternatives considered:
  - Holm gives the same threshold for the one remaining test.
  - A joint stepdown such as Romano-Wolf would need all strategies resampled together on one dataset, which does not
    apply across different instruments.
- The real protection remains the untouched validation period, which needs its own approval.

**Bootstrap (for the evaluation SPEC; nothing is computed in Stage A):**
- **Series:** one value per session with a trade = strategy net return minus the equal-weighted 9-ETF gross return
  over the same 10:01-15:59 interval. Sessions without a trade are counted and excluded.
- **Method:** stationary block bootstrap (Politis-Romano), expected block length **20 sessions**, 10,000 resamples,
  fixed seed. One-sided p = share of re-centred resampled means at least the observed mean.
- **Dependence assumptions:** excess returns may be correlated over days to weeks (sector regimes, volatility
  clustering, persistent news). Blocks of about a month are assumed to capture this, and blocks are treated as
  roughly independent.
- **Sensitivity:** block lengths 5 and 60 are also computed. The test **fails if p ≥ 0.0167 at either 20 or 60**
  (the conservative choice when dependence is longer than assumed).
- **The random-ETF baseline** (10,000 runs, one uniform ETF per session, same dates and holding period) tests
  selection skill. Its draws are independent across days, so it understates dependence. It is a second check (at least
  the 98.4th percentile required), not a replacement for the bootstrap.

## 7. Executable entry, exit and stop fills (for the evaluation SPEC)

A minute bar's open or close is **one trade print**, not a price our order was sure to get. The model therefore adds
costs to a print and flags cases where the print cannot carry the fill:

| Event | Timing | Modelled fill | Not attainable / ambiguous when |
|---|---|---|---|
| Decision | 10:00:00, using bars through 09:59 (complete at 10:00:00) | none | any ETF lacks 30 bars: no trade |
| Entry | order 10:00; **1-minute latency assumed** | open of the 10:01 bar + max(observed ETF half-spread, model half-spread) + model slippage, per cost tier | no bar from 10:01 to 10:05: no trade. Shares above 10% of the volume of the bars 10:01-10:05: AMBIGUOUS |
| Stop (stop-market, 1.0% below the modelled entry) | from the entry bar | triggers when a bar's low ≤ stop. Fill = the stop, or that bar's open if it opened below the stop, minus half-spread minus the **severe** tier's slippage (stops fill in falling markets) | stop and exit in one bar: stop first. Stop in the entry bar: stop (worst case) |
| Exit | order at 15:59:00 | **open of the 15:59 bar** (not its close: an order sent at 15:59:00 cannot trade at that minute's last print) - half-spread - model slippage | no bar 15:55-15:59: AMBIGUOUS, last close, severe tier |

- *Changes from PLAN.md, disclosed:*
  - the exit moves from the 15:59 close to the 15:59 open;
  - the volume check uses 10% of five bars, instead of 1% of one bar, a fill-size plausibility check;
  - stop slippage uses the severe tier.

  All are fixed before any data.
- **More than 5% AMBIGUOUS trades rejects the run**, because the data cannot carry the conclusion. Ambiguous trades
  are reported both included and excluded.
- These remain approximations. Only real fills measure slippage, and paper fills do not.

## 8. Stage A outputs, and what they cannot show

**Outputs:**
- `FINDINGS_etf_spreads.md` and `.json` (statistics only, no raw quotes in git);
- the gate result per ETF;
- per date: the SIP leader, the IEX leader, and the share of ETFs with all 30 IEX bars;
- exploration-log entries.

**Leader agreement:**
- Needs at least 4 dates with complete data on both feeds. Otherwise it is **UNDETERMINED**, never passed.
- If IEX often lacks 30 bars per ETF, the rule as written would rarely trade live. That is reported as an
  implementability finding; relaxing the rule would be a new decision.

**Cannot show:** stress costs, slippage, fill rates, whether the effect exists, or profitability.

## 9. Decisions requested (in order; none taken)

| # | Decision | Effect |
|---|---|---|
| 1 | Approve sections 1-7 as the Stage A pre-registration text (threshold 3.0 bp or another value chosen now) | I build and test the two fetch guards offline; the pre-registration and code are committed before any request |
| 2 | After reviewing that commit: approve the Stage A fetch, run once | ≤ 624 requests, ≤ 102 MB, $0; findings and the gate verdict |
| 3 | Stage B (bars) or closing: only after the gate result | separate decision |

## 10. Decision 1 choices (owner-accepted 2026-11-21 17:23 UTC; DRAFT, not yet committed)

The owner accepted the eight choices below as proposed. They make sections 3, 4 and 8 more precise where those
sections were silent or ambiguous. Where they differ from earlier text, they replace it.

- **Still needed:** the owner's confirmation that sections 1-7 plus this section form the pre-registration
  (decision 1).
- **Not affected:** the candidate stays **PROPOSED**. Nothing has been fetched.

| # | Rule |
|---|---|
| D1a | Cost-gate threshold **S ≤ 3.0 bp**, inclusive (S = 3.0 passes). Fixed now; never changed after data is seen. |
| D1b | Signal bars are requested from the 09:30 bar to the **09:59 bar** (request end = 09:59:00 ET; the provider treats the end time as inclusive). Any response holding a bar that starts at or after 10:00:00 ET is refused and **not stored**; that date and feed are reported REFUSED (cutoff). |
| D1c | The 24-request A2 cap is enforced by a separate request counter capped at 24 around the A2 fetch. `trading/alpaca_client.py` is **not changed** (it is part of the frozen dry-run fingerprint). Caps above 600 (A1) or 24 (A2) are refused before any request. |
| D1d | SPY's reference values for windows E and X are **recomputed offline from the stored pilot quotes**, with the same method and no new request. SPY is never re-fetched. |
| D1e | An ETF's daily value is the time-weighted mean half-spread over **that day's measured windows only** (E, X or both). A day with no measured window has no daily value; it is never zero or imputed. |
| D1f | Feed agreement needs **at least 4 dates** complete on both feeds, otherwise UNDETERMINED. With at least 4, leaders agreeing on **fewer than 4 dates** gives NOT RUNNABLE LIVE AS SPECIFIED (research-only); otherwise NOT CONTRADICTED. Reported separately from the cost gate. |
| D1g | Signal bars use **`adjustment=raw`**, recorded in the output. |
| D1h | A **tie for the top rank** means no leader that day, reported as "tie for first". |

### 10.1 Clarifications R1-R5 (2026-11-21; DRAFT, not yet committed)

These add to D1a-D1h and change none of them. The owner kept R1-R3 and the R4 rule; R4 and R5 below are revised wording, pending the owner's review.

| # | Rule |
|---|---|
| R1 | **Unrounded comparison.** S is computed from exact time-weighted sums over each day's measured windows and compared with 3.0 bp unrounded: S > 3.0 fails, S = 3.0 passes. Rounding (4 decimals) is for display only; a value displayed as 3.0000 but above 3.0 fails and is flagged. Each window's exact value must agree with the reused method's rounded value within 0.00005 bp, or the analysis stops. |
| R2 | **Storage on actual bytes.** Each data file is produced in memory and its exact size checked before it is written: bytes on disk + this file + the room kept for logs (A1 1 MB, A2 100 kB) ≤ the cap (A1 100 MB, A2 2 MB). A file that does not fit is not written and the run stops. The request log and result summary are checked the same way before writing; if they do not fit, neither is written and the run is incomplete. The per-request estimates (3 MB, 150 kB) only skip requests whose data could not be kept. |
| R3 | **Request limits are aggregate and per cell.** A1: 600 requests in all, and 15 pages per date-window-ETF. A2: 24 requests in all, and **2 per date-feed**, counting every HTTP request (pages and rate-limit retries). A cell over its limit is marked missing, nothing is stored, and the run continues. Enforced by counters in front of the client; `trading/alpaca_client.py` is not changed. |
| R4 | **Verdict after a run stop (revised 2026-11-21).** Both verdicts are decided from the fetch's own completion record, not from what the analysis happens to find. A run is complete only if the fetch recorded no stop, both logs were stored, and every scheduled cell was tried. For the quotes, a scheduled window counts as **tried** only if it was fetched and stored (fully, or up to its 15-page cap). A window that was not fetched, not requested, stopped by a cap, not stored, refused by the provider, or **missing from the fetch record** counts as **untried**. An incomplete run never gives NOT CONTRADICTED; it gives **UNDETERMINED (incomplete run)**, with partial counts reported. This holds even when all 108 windows were fetched but the logs did not fit, and when only the last window was refused. Example: a stop after 4 complete, agreeing dates gives UNDETERMINED (incomplete run). **One exception:** an unfavourable verdict is conclusive if the untried part could not change it. Cost gate: an ETF above 3.0 bp on a day whose E and X windows were both tried (S is a maximum, so more data can only raise it). Feed agreement: agreeing dates + dates not fully tried < 4. |
| R5 | **No outcome return (revised 2026-11-21).** Stage A uses the E and X quotes for spread calculations only (ask - bid over that same quote's midpoint) and **never calculates an entry-to-exit return**, or any other outcome return, even approximately. **"Output" means the findings and the logs:** the findings files, gate results and analysis summaries, and the request log and fetch result. No output contains a price level or a return field; the code refuses one before writing. **The raw source quotes and signal bars are inputs:** they are retained as fetched, in the git-ignored data folder, so spreads and ranks can be recomputed. They are read only by the spread calculation and the signal-window rank (09:30-09:59, known at 10:00). |

**Shared fetch rules:**
- Quotes are requested in date → window → ETF order.
- A reached cap, a page-cap overflow, coverage below 95%, or a provider refusal is labelled and counted. It is never
  padded, never retried beyond the client's existing rate-limit handling, and never counted as a pass.
