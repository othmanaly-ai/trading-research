# Decision 2 for review: one Stage A collection (NOT APPROVED)

Status: **for the owner's review only.** Nothing has been fetched. The candidate stays **PROPOSED**. This packet
authorizes nothing; the collection command refuses to run until the owner writes the approval file in section 6.

What Decision 2 would allow: **one** read-only data collection for Stage A, as pre-registered in
`STAGE_A_PREREGISTRATION.md` (approved 2026-11-21, SHA-256 f680b0da...). It measures sector-ETF spreads (A1) and
whether the SIP and IEX feeds pick the same leading ETF (A2). It computes no strategy return and touches no holdout
date.

## 1. The exact command

Run by the owner from a normal PowerShell window in `C:\TradingProject`:

```powershell
.venv\Scripts\python -m trading.sector_stage_a plan
.venv\Scripts\python -m trading.sector_stage_a collect
```

`plan` is offline: it prints the scope and limits below and makes no request. `collect` is the one collection.

## 2. Scope

| Item | Value |
|---|---|
| Symbols (9) | XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY (SPY is not re-fetched; pilot values are reused) |
| Dates (6, development period only) | 2016-03-28, 2017-01-06, 2018-06-07, 2019-01-31, 2020-01-02, 2021-04-23 |
| A1 quotes | feed **sip**; windows E 10:00-10:03 ET and X 15:58-16:00 ET; 108 cells; at most 15 pages per cell |
| A2 signal bars | feeds **sip** and **iex**; 1-minute bars 09:30-09:59 ET (nothing at or after 10:00:00); `adjustment=raw`; 12 cells; at most 2 requests per cell |
| Endpoints | only `https://data.alpaca.markets/v2/stocks/quotes` and `/v2/stocks/bars`, HTTP GET; nothing to the paper host |
| Output folder | `data/feasibility/sector_stage_a_<UTC time>/` (git-ignored): `a1/`, `a2/`, `findings.json`, `REPORT.txt` |

## 3. Limits

| Limit | A1 | A2 | Total | Enforced by |
|---|---|---|---|---|
| Requests | 600 | 24 (2 per cell) | **624** | a separate counter for each part; a cap above 600 or 24 is refused |
| Storage, actual bytes incl. logs | 100 MB (1 MB kept for logs) | 2 MB (100 KB kept for logs) | **102 MB** | checked before each file is kept; findings and report checked against 102 MB |
| Money | $0 | $0 | **$0** | only the two free historical-data endpoints can be sent; any other URL is refused before sending |

Expected use (from the SPY pilot's rates): roughly 150-400 requests and 10-40 MB.

About $0: historical data older than 15 minutes is free on Alpaca's free plan, and these dates are years old. The
command cannot reach any account, subscription or order endpoint. Whether the account is still on the free plan was
not checked offline.

## 4. Before any request (refusal = exit code 4, nothing created)

1. `research/candidates/sector_relative_strength/DECISION_2_APPROVAL.json` exists and records decision 2 as approved.
2. `STAGE_A_PREREGISTRATION.md` is committed, unchanged, and hashes to the approved f680b0da....
3. No earlier `data/feasibility/sector_stage_a_*` folder exists (Stage A runs once).
4. Paper keys are present (missing keys: exit code 2, nothing requested).

## 5. Stop conditions during the collection

| Event | What happens | How the report shows it |
|---|---|---|
| A1 reaches 600 requests | A1 stops; the rest of A1 is NOT FETCHED; A2 still runs within its own 24 | UNDETERMINED (incomplete run): run stopped: request cap... and every untried window listed |
| A1 storage would pass 100 MB | that window is not stored; A1 stops | UNDETERMINED (incomplete run): run stopped: storage cap... |
| Provider refuses a quote request (e.g. 403) | no retry; the rest of the quotes are NOT REQUESTED | quotes path stopped after an access failure (HTTP x at window) |
| A cell passes 15 pages | that window is INCOMPLETE COVERAGE, never padded | counted as not measured |
| A2 reaches 24 requests | A2 stops | UNDETERMINED (incomplete run): run stopped: request cap... |
| An A2 cell needs a 3rd request | that date and feed are INCOMPLETE (per-cell limit) | listed under dates not fully attempted |
| IEX bars refused for a date | that date and feed are UNAVAILABLE; the run goes on | listed under not measurable |
| A bar at or after 10:00:00 arrives | the response is refused and not stored | REFUSED (cutoff) |
| Logs do not fit the storage cap | logs not stored; the run counts as incomplete | UNDETERMINED (incomplete run): logs not stored (...) |
| Any field with a price level or return in an output | refused before writing | the run fails; nothing is written |

An incomplete collection is never a pass: it is reported UNDETERMINED with the exact missing windows or dates.
Rate-limit handling is the existing bounded retry in the read-only client; every retry is counted.

## 6. How the owner would approve (owner only; never written by Claude)

Create `research/candidates/sector_relative_strength/DECISION_2_APPROVAL.json` containing:

```json
{"decision": 2, "approved": true, "approved_by": "owner", "date": "YYYY-MM-DD", "scope": "one Stage A collection as in DECISION_2_FOR_REVIEW.md"}
```

The command checks only `decision` and `approved`; the other fields are the owner's record.

## 7. Offline verification (synthetic data only)

`tests/test_sector_stage_a_collect.py`, 9 tests, all passing:
- no approval file: `collect` exits 4 before credentials, the network or any output folder are touched;
- the real approval file does not exist; `STATUS.json` is PROPOSED;
- a changed pre-registration or an earlier collection folder is refused;
- limits are 624 requests, 102 MB, $0; only the two free endpoints can be sent;
- a full synthetic collection uses 120 requests and stays inside every limit;
- a synthetic collection needing 1,656 requests stops at exactly 624 (600 + 24), and the report says why;
- findings that would pass 102 MB are not written.

## 8. Not covered by this decision

Holdout dates, strategy returns, Stage B, changing the candidate status, and any order or paper-host request.
