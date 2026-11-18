# Release checklist toward a reviewable real-money release candidate

Written 2026-11-12. **What this is:** one list of what a real-money release would require, each item backed by evidence
in this project or by a named owner decision. It authorizes nothing, starts nothing and changes no rule, threshold or
waiting period. It reuses the requirements already written in `docs/DRY_RUN_ACCEPTANCE.md`,
`docs/AUTO_TRADING_ROADMAP.md`, `docs/READINESS_CHECKLIST.md`, `docs/PAPER_MECHANICS_SESSION_PLAN.md` and
`docs/EXECUTION_POLICY_DECISIONS.md`.

**Live copy:** the city's Research desk → Command Centre → *Release checklist* (`/api/release`, built by
`trading/dashboard/release_checklist.py`). Statuses that depend on records are read from them each time; each status
links to its evidence files.

**Current verdict: NOT A RELEASE CANDIDATE.** Strategy: **NO APPROVED ACTIVE STRATEGY.**

## How to read it

| Status | Meaning |
|---|---|
| **Implemented and verified** | Built, and evidence verifies it where it matters. For a broker-execution control that means tested **against the paper broker and authorized**: no execution item qualifies today. |
| **Implemented and tested offline only (not at a broker)** | Built and tested with synthetic fixtures and an injected fake or simulated transport. Never exercised against Alpaca's paper API, and not authorized. (Before 2026-11-16 these items were labelled "verified"; the label overstated them.) |
| **Implemented but unverified** | Built, but the evidence that would verify it does not exist yet. |
| **Missing** | Not built, or no evidence. |
| **Awaiting an owner decision** | Waits for a decision named below. |

**The four categories are judged separately.** Passing one never implies another passes:
- operational reliability says nothing about whether orders work;
- working orders say nothing about whether a strategy has an edge;
- an edge says nothing about whether the owner has authorized anything.

A count of passing tests is never a readiness claim. It is a precondition at most.

## A. Operational reliability

| Id | Requirement | Status | Evidence |
|---|---|---|---|
| OP1 | Milestone 1: five consecutive PASS dry-run sessions on one committed fingerprint | Implemented but unverified | Classified sessions read from production on 2026-11-17 (after the close): 2026-11-11 **PASS**, 11-12 **INCOMPLETE**, 11-13 **PASS**, 11-16 **INCOMPLETE**, 11-17 **INCOMPLETE** (late starts; no 09:25 check). Current streak 0 of 5. The dashboard reads the live streak from records. Authoritative count: `python -m trading.operations acceptance` in a normal PowerShell window. Fingerprint `6cc6999855edd4f1`. |
| OP2 | Session rules fixed before evidence | Implemented and verified | `docs/DRY_RUN_ACCEPTANCE.md`; operations tests |
| OP3 | One supervised data worker; daily evidence report finalized | Implemented and verified | 2026-11-11 and 2026-11-12 reports FINALIZED; 0 downtime, 0 API failures |
| OP4 | On-time start every session | **Awaiting owner decision O1** | 2026-11-12 failed only on start time: the PC was shut down at 01:04 ET and startup ran at 09:30 ET |
| OP5 | Every process stop explained by a record | Implemented but unverified | The city server started 2026-11-11 20:46 ET stopped about 23:25 ET with no stop record; cause not proven |
| OP6 | Offline suite passes at the frozen code | Implemented and verified | Full-suite result recorded in `PROGRESS.md` |

## B. Broker execution (paper)

Every execution control carries four separate stages in the live copy: **implemented · tested offline · tested
against paper · authorized**. Today every control below is implemented and tested offline; **none** is tested against
the paper broker and **none** is authorized (policy and session-limit values unset; the runner's settings recorded in
`docs/PAPER_TEST_DECISION_SHEET.md` only; no validated written authorization). A file that merely exists never makes a
stage YES.

| Id | Requirement | Status | Scope / evidence |
|---|---|---|---|
| EX1 | Append-only order and fill records; totals from the ledger only | Tested offline only | `trading/execution_lab/ledger.py`, `tests/test_execution_core.py` |
| EX2 | Unknown outcomes never resubmitted; resolved only by lookup | Tested offline only | |
| EX3 | Duplicate and out-of-order updates applied once | Tested offline only | |
| EX4 | Partial fills, cancel/fill races, inactive bracket legs | Tested offline only | |
| EX5 | Kill switch checked at validation and again just before sending | Tested offline only | fail closed |
| EX6 | Intended-account checks before every entry | Tested offline only | account identity recorded in `config/intended_paper_account.json` |
| EX7 | **Session limits:** position, open orders, exposure, test loss; entry budget separate from reserved cleanup capacity (exits, protective stops, cancels) | Tested offline only | **added 2026-11-12**; partial fills, unknown outcomes and pending cancels are reserved for; retries beyond one exit per symbol are not (sized by your budgets, S1). `trading/execution_lab/session_limits.py`, `tests/test_session_limits.py` |
| EX8 | Recovery after a genuinely fresh process restart | Tested offline only | 14 crash drills plus subprocess restart tests |
| EX9 | Independent accounting and reconciliation | Tested offline only | differences recorded, never forced |
| EX16 | Protective stop **1 % (your setting) below the average fill price**, rounded down to the cent; partial-fill states explicit; stop distance bound to the authorization | Tested offline only | **2026-11-16**; refused while the entry is PARTIALLY_FILLED, CANCEL_PENDING or UNKNOWN, or when fills are not fully recorded (`tests/test_paper_controls_completion.py`) |
| EX17 | **Entry cutoff** (no new entry at or after 11:15 ET) with cleanup until the window ends (11:30 ET) | Tested offline only | **2026-11-16**; boundaries and both time-zone seasons tested; bound to the authorization |
| EX18 | **Dry-run exclusion** before every paper write | Tested offline only | **2026-11-16**; runner process, run record, decisions or report for the date refuse the write; unreadable or ambiguous evidence refuses too; outside the frozen operations code |
| EX19 | **Quote validation**: newest quote, complete, bid below ask, not future-dated, at most 5 s old (your setting) on the broker clock, rechecked just before each priced write | Tested offline only | **2026-11-16**; IEX quote only (one exchange); paper-simulator fills against it unverified |
| EX20 | Halted, expired or restarted sessions keep read-only observation until flat is verified or you stop it | Tested offline only | **2026-11-16**; the report says why observation ended; nothing is sent after expiry |
| EX10 | Execution-policy values | Tested offline only | **2026-11-17 (item 17):** all 11 recorded in code from the owner's 2026-11-12 choices; enforced in offline tests (`tests/test_item17_settings.py`); they permit nothing without the written authorization (S6) |
| EX11 | Session-limit values for the paper test | Tested offline only | **2026-11-17 (item 17):** all 6 recorded in code (groups 1, 2, 4); enforced in offline tests; permit nothing without S6 |
| EX12 | Paper-only network transport | Tested offline only | built 2026-11-12 (owner items 15-16); never connected (`tests/test_paper_transport.py`) |
| EX13 | Supervised session runner | Tested offline only | never run; every write refused until the owner's settings and authorization exist (`tests/test_paper_session.py`) |
| EX14 | Broker behaviours confirmed at the paper broker | Missing | only the supervised paper test can establish them |
| EX15 | Real-world fill quality and slippage | Missing | **paper fills cannot establish it**; only real-money fills can |

## C. Strategy performance

| Id | Requirement | Status | Evidence |
|---|---|---|---|
| ST1 | An approved active strategy | Missing | **NO APPROVED ACTIVE STRATEGY** (`config/approved_strategies.json`) |
| ST2 | Development evidence of an edge after stress costs | Missing | 001 and 002 failed; pre-holiday rejected; H4 not supported |
| ST3 | Held-out validation and final evaluation | Missing | never retrieved; nothing has earned them |
| ST4 | Measured execution costs at trading times | Missing | opening-minute pilot only; quote semantics unanswered |
| ST5 | Shadow observation (Milestone 2) | Missing | needs ST1 and OP1 |
| ST6 | Next hypothesis and locked specification | **Awaiting owner decision R3** | `research/candidates/HYPOTHESES_2026-11-12.md` |

## D. Owner authorization

| Id | Requirement | Status | Evidence |
|---|---|---|---|
| AU1 | Intended paper account confirmed | Implemented and verified | confirmed 2026-11-12 01:30 UTC; identification only |
| AU2 | Written paper-test authorization | **Awaiting owner decision S6** | only the owner writes `config/paper_order_test_authorization.json`. Never shown as verified because the file exists: only the session's own checks validate it (since 2026-11-16 it must also state `stop_distance_pct`, `entry_cutoff_et` and `max_quote_age_seconds`) |
| AU3 | Strategy approval | **Awaiting owner decision R3** | none |
| AU4 | Approval to build the paper transport and runner | Implemented and verified | approved 2026-11-12 (items 15-16: build and offline test only) |

## E. Live-release boundary (live trading stays technically unavailable)

| Id | Requirement | Status |
|---|---|---|
| LV1 | Live trading technically unavailable | Implemented and verified: only `paper-api` and `data` hosts are allowed, and `trading/alpaca_client.py` is GET-only (tests enforce both) |
| LV2 | Separately verified live account and environment identity | Missing |
| LV3 | Owner-set live limits | Awaiting owner decision L1 |
| LV4 | Written live authorization | Awaiting owner decision L2 |
| LV5 | Operational recovery proven for live use | Missing |
| LV6 | Bounded initial deployment | Missing |

### What a later live release would require (none of it is built or proposed for this milestone)

1. **Its own milestone and approval.** A new owner decision that explicitly allows a live mode. Nothing in this
   milestone weakens the host allowlist or adds writes to the read-only client.
2. **Separate identity checks.** The live account and environment must be identified the same way the paper account was
   (a one-way reference and an owner confirmation). They must be checked before every write, in a separate
   configuration, so a paper record can never satisfy a live check. Live keys are never loaded by paper or research
   code, and never shown in chat.
3. **Explicit live limits.** The owner sets these separately from the paper-test limits and from
   `OWNER_BASELINE_2026_11_03`, and software enforces them the same way as EX7. Unset means blocked.
4. **Written authorization.** It names the strategy version, account, instruments, limits, dates and expiry. It is
   written by the owner, never by Claude.
5. **Proven operational recovery.** Process stop and restart, broker outage, unknown outcomes, kill switch and manual
   takeover, all shown with records. Paper-session evidence is a prerequisite, not proof.
6. **A bounded first deployment.** A small size, a short duration, review points, stop rules and a rollback, written as
   its own proposal.
7. **No inherited claims.** Paper fills do not establish live fill quality or slippage. Backtests and replays are not
   broker results.
8. **Strategy evidence.** An approved strategy that passed development and held-out evaluation, and its shadow period.

## Decisions required, in small groups

None of these is recorded as approved. Each **proposed default** is a suggestion for you to accept, change or reject.

**Group 1: keep the dry run counting (operational)**
- **O1 How to guarantee an on-time start.** Today's session failed only because the PC was off until 09:00 and
  startup ran at 09:30.
  - Proposed default: you keep the PC on overnight on trading days (or turn it on by 08:30 ET), and run
    `python -m trading.startup` before 08:45 ET.
  - Alternative: approve a scheduled task. That is a new standing configuration, so it needs your explicit decision;
    CLAUDE.md forbids installing one without it.
  - Consequence: until starts are reliable, the five-session count cannot complete. The earliest acceptance is now after
    the close on 2026-11-19, and only if 11-13, 11-16, 11-17, 11-18 and 11-19 all pass.

**Group 2: paper-test scope and limits (needed before any paper order)**
- **S1 Session-limit values.** The six blanks in `docs/PAPER_MECHANICS_SESSION_PLAN.md` section 2: largest position,
  open orders, exposure in dollars, test-loss limit, reserved cleanup orders, cancel requests (entry count is A1).
  One fill-in sheet: `docs/PAPER_TEST_DECISION_SHEET.md`.
  - Consequence: unset blocks every entry; nothing can be sent.
  - The earlier proposal (1 share of SPY, 1 open order, $1,000, $5, 4 orders, 3 cancels) is kept there as a
    reference, **not** as a chosen value.
- **A1-A6 Execution-policy values** (order type, time in force, protection method, unprotected time, unknown and cancel
  escalation timing, emergency exposure action): `docs/PAPER_TEST_DECISION_SHEET.md`.
- **S3 Approve building the paper network transport and session runner.** Building them sends nothing; they would stay
  disabled until S6.

**Group 3: authorization (only after Group 2 and Milestone 1 acceptance)**
- **S5** A test day without a dry run.
- **S6** The written authorization file (owner only).

**Group 4: research direction**
- **R3 Next hypothesis.** `research/candidates/HYPOTHESES_2026-11-12.md` compares two options. Its honest finding is
  that current evidence supports no strong candidate. The recommended next step costs no development data: approve the
  pre-registered spread measurement and a minimum-edge rule first.

**Group 5: live (later; not requested now)**
- **L1** live limits, and **L2** live authorization. Listed so the boundary is visible. No action is requested.
