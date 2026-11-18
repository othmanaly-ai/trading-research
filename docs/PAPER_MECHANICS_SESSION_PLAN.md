# Final test plan: one supervised paper-order mechanics session (PROPOSED; NOT AUTHORIZED; NOTHING SENT)

Written 2026-11-11 under owner decision **P0**: paper-order mechanics may be developed and tested independently of
strategy approval. That changes sequencing only. It approves **no** strategy, **no** live trading and **no** paper-order
submission.

**Updated 2026-11-12.**
- The intended account is now confirmed (identification only).
- The owner-selected values are shown as **blanks** (`____`). The earlier proposed numbers stay in a separate
  "reference only" column; they are not chosen values.
- Software now enforces the session limits offline (section 9).
- Nothing was submitted, and no transport exists.

**Updated 2026-11-16 (documentation correction; no new policy choice).**
- Sections 4, 5 and 8 described a session without a protective stop. They now match the owner's recorded group-3
  decision (stop after fill, 2026-11-12) and what the runner does.
- Section 2 lists the three runner settings bound to the authorization (stop distance, entry cutoff, quote age) as
  blanks.
- Section 9 lists the controls completed offline on 2026-11-16. Nothing was submitted; nothing is authorized.

This plan supersedes nothing in `docs/PAPER_TEST_PLAN_DRAFT.md`. It is the smallest practical session that plan
allows; its safety controls C1-C12 still apply.

## 1. Account and endpoint

**Endpoint: verified by construction.**
- Trading host `https://paper-api.alpaca.markets`, the only trading host allowed in this project (`CLAUDE.md`,
  `trading/alpaca_client.py`).
- The session controls refuse any other host (tested).
- No live host is reachable: no network transport exists today, and the one to be built allows the paper host only.

**Account: CONFIRMED by the owner (identification only).**
- `config/intended_paper_account.json`: account reference **`df0ca3cbd37a`**, a one-way hash of the account id.
  - Recorded by Claude at the owner's explicit instruction.
  - Confirmed 2026-11-12 01:30:27 UTC, after the owner checked Alpaca's Paper Trading dashboard (account number
    ending 4KLR).
  - Scope: identification only. No policy, no broker-write networking, no orders.
- Read-only check 2026-11-12 ~01:20 UTC: ACTIVE, not blocked, no positions, no open orders.
- **Every entry re-checks it:** the preflight and every entry require the answering account's reference to equal this
  value, with status ACTIVE and no block flags.
- **Same account, no bypass:** the session uses the account the dry run uses, and only **after** Milestone 1 is
  accepted (five consecutive PASS sessions, unchanged).

## 2. Instruments, test actions and owner-selected limits

| Item | Owner value | Earlier proposal (reference only, not chosen) | Enforced by |
|---|---|---|---|
| Instrument | `____` | SPY only | session runner (to be built, S3) |
| Order type / time in force | `____` | limit / `day`, `order_class` simple; no market, stop, bracket, short, extended-hours or fractional orders | execution policy A2 (unset blocks) |
| Quantity per order | `____` shares | 1 | policy `max_shares_per_order` (A1) |
| Largest position at any moment | `____` shares | 1 | `session_limits.max_position_shares` |
| Most open orders at once | `____` | 1 | `session_limits.max_open_orders` |
| Largest exposure | $`____` | $1,000 | `session_limits.max_gross_notional` |
| Test-loss limit (realized plus marked, fees included) | $`____` | $5 | `session_limits.test_loss_limit` |
| Entry orders in the session (entry budget) | `____` | 2 | policy `max_orders_per_session` (A1) |
| Risk-reducing orders: exits and protective stops (reserved; entries cannot use them) | `____` | 2 | `session_limits.max_cleanup_orders` |
| Cancellation requests, planned and emergency (reserved) | `____` | 3 | `session_limits.max_cancel_requests` |
| Unprotected-time escalation threshold (NOT a guaranteed maximum: exposure continues until a stop or exit is confirmed) | `____` s | 300 | policy `max_unprotected_seconds` (A3) |
| Limit-price bound for marketable orders | `____` % through the quote | 0.10% | session runner |
| Resting-order price (step 1) | at least `____` % below the last trade | 5% | session runner |
| Window | `____`-`____` ET | 10:30-11:30, nothing new after 11:15 | session runner |
| Protective stop (stop after fill) | `____` % below the average fill price | — | session runner `stop_distance_pct`, bound to the authorization |
| Entry cutoff | no new entry at or after `____` ET | (see Window) | session runner `entry_cutoff_et`, bound to the authorization |
| Maximum quote age | `____` s (broker clock) | — | session runner `max_quote_age_seconds`, bound to the authorization |

The owner's chosen values for every blank are recorded, with dates and provenance, in
`docs/PAPER_TEST_DECISION_SHEET.md` ("Owner choices recorded so far"). Since 2026-11-17 they are the code's settings
(approval-sheet item 17). They authorize nothing: the test date, window, expiry and the written authorization (S6)
are still unset, and the authorization's values must equal these settings or every write is refused.

**Rules that do not need a value:**
- Every blank left empty **blocks** the action it governs. The software never fills in a default.
- These caps are separate from, and must not loosen, `OWNER_BASELINE_2026_11_03` (unchanged). They are not strategy risk
  limits.
- **Reserved cleanup capacity (2026-11-12):** before every entry, enough exit, protective-stop and cancel capacity must
  remain to clean up everything that could still be open, including the new entry: partial fills, unknown outcomes and
  pending cancellations count. Retries beyond one exit per symbol are not reserved. Sizing guide:
  `docs/PAPER_TEST_DECISION_SHEET.md` section 5.

## 3. When

On a trading day **after Milestone 1 is accepted** on which you have **not** started the dry run (C1: never during a
dry-run session). Date: `____` (decision S5).

## 4. The session script (the only allowed actions)

| Step | Action | Expected and recorded |
|---|---|---|
| 0 | Preflight (`session_preflight`), read-only, **12 checks**: paper host; confirmed account; account ACTIVE, unblocked and matching; account flat; market open; kill switch off; Milestone 1 accepted; execution policy approved; **session limits set**; write permission for this one process; **broker clock offset measured** (quote age is measured on the broker's clock); **no dry-run runner or dry-run session for the date** (added 2026-11-16). | Any failure: stop, nothing sent |
| 1 | Order 1: buy, resting limit below the market (section 2 resting offset below the bid), `limit/day`. Ledger first, deterministic client order id. | Acknowledgement recorded. An acknowledgement is not a fill. |
| 2 | Look it up by client order id; list open orders. | Visible; lookup delay measured |
| 3 | Cancel request for order 1 (DELETE). Poll until `canceled`. | A request is not a confirmation; time to confirmation measured |
| 4 | Order 2: buy, marketable limit within the bound (above the ask), `limit/day`. If not filled within `____` s: cancel request and wait for confirmation. | Fill via REST activities; execution id recorded once across repeated polls |
| 5 | **Protective stop (stop after fill, owner decision group 3, 2026-11-12):** once order 2 is final, order 3 is a `stop/day` sell for the filled quantity, `____` % below order 2's **average fill price** (rounded down to the cent). Then a cancel request for order 3, confirmed before any exit is sent, so that the stop and the exit can never both be working. If order 3 filled before its cancellation was confirmed, the position was closed by the stop: no exit is sent, and the session goes to step 7. | Stop acknowledged, then cancellation confirmed (or the stop's fill recorded) |
| 6 | Order 4: sell the position, marketable limit within the bound (below the bid, `exit_position`). **Only if order 4 has not filled within `____` s:** cancel it, wait for confirmation, then one contingency exit within the bound against a fresh quote, **if the cleanup budget allows**. | Position 0, or escalation to the owner |
| 7 | Final reconciliation: orders, fills, position and cash against the broker. Write permission returns to off. If anything is still open, read-only observation continues until flat is verified or you stop it. | Section 7 |

**What the protective stop does and does not do in this script:** it is placed and then cancelled to test the
broker's stop handling (placement, acknowledgement, cancellation). It protects the share only while it is working.
From its confirmed cancellation until the exit fills, the share is held without a stop; the exit order itself is the
protection then. Every order price comes from a validated quote (section 9), except the stop, which comes from the
actual fill.

**Not tested at the broker (covered offline instead):**
- duplicate or out-of-order updates;
- partial fills and cancel/fill races;
- crashes and restarts at each crash point;
- unknown outcomes and wash-trade rejection;
- inactive bracket legs and client order id reuse;
- manual-account mismatches;
- limit breaches.

None is deliberately triggered at the broker.

## 5. Required protection and emergency behaviour

- **Protection:** a broker-side **stop after fill** (owner decision group 3, 2026-11-12, recorded in
  `docs/PAPER_TEST_DECISION_SHEET.md`): a real `stop/day` sell, the owner's percentage below the entry's average fill
  price, placed in step 5 and cancelled before the exit (section 4). *Corrected 2026-11-16: until then this section
  said that no protective stop existed, which no longer matched the recorded decision or the runner.*
  - The stop does **not** guarantee a maximum loss: a stop sell becomes a market order when triggered and can fill
    below its price.
  - The position and exposure caps (S1) bound the size.
  - The unprotected-time threshold (A3) and the test-loss trigger do **not** bound the duration or the loss. They block
    entries and alert you.
  - Exposure continues until a protective stop or an exit is **confirmed** by Alpaca.
- **When the unprotected time is exceeded:** action `____` (decision A3: `block_and_alert` or `close_exposure`).
  - `close_exposure` is **not implemented**: choosing it leaves the action unresolved and blocks.
- **Emergency stop** (kill switch on, a limit breach or the owner's word):
  - New entries are blocked at once; this is recorded and survives a restart.
  - Cancellation is requested for every live entry.
  - Remaining exposure is handled by action `____` (decision A6: `leave_for_owner` or `close_exposure`). Nothing
    liquidates automatically today.
- **Risk-reducing writes** (cancel, exit, protective stop) are never blocked by the kill switch, unset values or the loss
  limit. They use the **reserved** cleanup budgets, which entries cannot consume, and they never exceed the written
  authorization. When a cleanup budget is used up, the action is refused, recorded and escalated to you. Remaining
  exposure is reported as unresolved, never as resolved.
- **Blocker that needs your policy, not a default:** if exits keep failing to fill, how many retries to allow is the
  size of the cleanup budgets you choose. No automatic liquidation exists (A3/A6 `close_exposure` is not implemented).

### When cleanup capacity is exhausted (simulated offline 2026-11-12)

Simulated offline (fake broker), with the **recommended, unapproved** budgets of 3 cleanup orders and 3 cancels:
- the script ran with one contingency exit;
- when that contingency exit also did not fill, its cancel request was **refused**;
- the second exit order was left **working at Alpaca**, with **1 share still held**.

What the software does then (offline-verified, `tests/test_session_limits.py`):
- **One alert lists everything still open together:** the remaining position and every working or uncertain order (a
  pending cancellation stays "CANCELLATION PENDING", never assumed cancelled).
- **Nothing is called finished, flat or safe.** The emergency-stop report stays INCOMPLETE.
- **It sends nothing beyond the authorized budgets.**
- **The owner instruction:** in Alpaca's paper dashboard, first inspect and cancel or confirm every listed order, and
  only then decide on a manual exit. Never place a replacement exit while an earlier sell may still be working; both
  could fill.
- **Observation continues:** read-only polling, reconciliation and alerts keep running. A late fill of the pending
  order is still recorded.

### The permission window ending does not cancel anything at the broker

`window_et` and `expires_utc` end the permission to SEND. They do not cancel, close or resolve anything at Alpaca:
- a `day` order stays working until it fills, is cancelled or the market closes;
- a held share stays held.

Anything open at expiry is reported as unresolved and handled as in the exhaustion case above.

## 6. Unknown-order and cancellation escalation

**Unknown submission outcome** (no response, timeout, or unexpected status on a write):
- Never resubmit.
- Stop new entries.
- Look the order up by client order id every `____` s; escalate to you after `____` s (decision A4).
  - **Found and open:** cancel request, then wait for confirmation.
  - **Found and filled:** exit within the budget; otherwise escalate.
  - **Not found:** it stays UNKNOWN. Absence is not proof.
- After escalation: kill switch on, send nothing more, and you review the account in Alpaca's own dashboard.
- The session ends **INCOMPLETE** until every order is resolved by broker evidence.

**Unconfirmed cancellation:**
- Re-read the order after `____` s and escalate (decision A5).
- A filled-before-cancel result is recorded as such, never as cancelled.

## 7. Stop conditions and final reconciliation

**Stop conditions** (any one ends new orders immediately; then cleanup only):
1. A preflight or before-entry check fails: kill switch, account, host, or limits unset.
2. An undocumented response or unsupported order status.
3. Any UNKNOWN outcome.
4. Any reconciliation discrepancy: position, cash, a foreign order, or an order missing at the broker.
5. Any session-limit breach: position, open orders, exposure, test loss, cleanup-order or cancel budget. Software
   records the emergency stop.
6. The unprotected-time escalation threshold is exceeded. This stops new entries; it does not end the exposure.
7. The end of the window, or you say stop.
8. Any error in the ledger or the process.

**Final reconciliation must show:**
- 0 positions and 0 open orders at the broker;
- every ledger order terminal, none UNKNOWN or CANCEL_PENDING;
- broker cash equal to ledger cash, or every difference listed (fees included), never forced to balance;
- a reconciliation-complete event as the last ledger entry.

A session report states which documented behaviours held and lists the measured values.

## 8. Deliberate omissions (smallest scope)

- **No stop kept working during the exit.** A stop sell working next to the exit sell could let both fill, so the stop
  is cancelled, and its cancellation confirmed, before the exit is sent (section 4, step 5). *Corrected 2026-11-16:
  this item previously read "No protective stop"; the owner chose stop after fill on 2026-11-12, and the runner places
  it.*
- **No bracket orders.** Bracket legs (inactive until the entry fully fills) stay modelled offline only.
- **No slippage claim.** Paper fills test order handling and Alpaca's simulated execution. They cannot establish
  real-world slippage.

## 9. Controls required before the first order

| Control | State |
|---|---|
| Kill switch checked at validation and immediately before sending | built and verified offline |
| Intended-account check before every entry | built and verified offline; account confirmed |
| Unknown-outcome handling, no resubmission | built and verified offline |
| Partial fills, cancel races, duplicate updates | built and verified offline |
| Restart recovery in a fresh process | built and verified offline (14 drills plus a limits restart test) |
| Independent accounting and reconciliation | built and verified offline |
| **Session limits** (position, open orders, exposure, test loss, reserved cleanup capacity separate from the entry budget) | **built and verified offline 2026-11-12** (`trading/execution_lab/session_limits.py`); values blank (S1) |
| Preflight (10 checks) | built; fails today, as intended |
| Execution-policy values | **UNSET** (A1-A6) |
| Paper-only network transport (`trading/paper_adapter/transport.py`) | **built and tested OFFLINE 2026-11-12** (items 15): exact paper host, path allowlist, no redirects or proxies, write gate before every POST/DELETE; never connected |
| Session runner (`trading/paper_adapter/session.py`, `python -m trading.paper_adapter check\|observe\|run`) | **built and tested OFFLINE 2026-11-12** (item 16): authorization, plan hash, window and expiry, owner settings, account identity and the order guard before every write; kill switch before entries; never run |
| **Protective stop below the average fill price** (`lab.protect(..., stop_pct)`) | **implemented and tested OFFLINE 2026-11-16**: the approved percentage below the entry's average fill price from its recorded executions, rounded down to the cent; PARTIALLY_FILLED, CANCEL_PENDING, UNKNOWN or unproven fills refused; the stop distance must equal the authorization's `stop_distance_pct` |
| **Entry cutoff** (`authorization.entry_cutoff_reasons`) | **implemented and tested OFFLINE 2026-11-16**: no new entry at or after `entry_cutoff_et` (America/New_York on the session date, that date's time-zone rules); cleanup writes continue until the window ends, within budgets and before expiry |
| **Dry-run exclusion** (`trading/paper_adapter/dryrun_exclusion.py`) | **implemented and tested OFFLINE 2026-11-16**: before EVERY write and in the preflight; a dry-run runner process, run record, decision or report for the date refuses the write; unreadable or ambiguous evidence refuses it; outside the frozen operations code |
| **Quote validation** (`trading/paper_adapter/quotes.py`) | **implemented and tested OFFLINE 2026-11-16**: the newest quote (latest-quote endpoint); complete; bid below ask; not future-dated; at most `max_quote_age_seconds` old on the broker's clock; checked when priced and again immediately before the order is sent |
| **Continued observation** (`observe_until_resolved`) | **implemented and tested OFFLINE 2026-11-16**: a halted, finished, expired or restarted session with anything open keeps polling and reconciling (read-only) until broker and ledger agree nothing is open, or you press Ctrl+C; the report says which |
| Written authorization | **not given** (S6) |

None of the controls above has been exercised against Alpaca's paper API, and none is authorized.

## 10. Broker behaviours this test itself would establish

These are documented by Alpaca but unverified by us. The test **measures** them; it does not assume them.
- An acknowledgement arrives, and its fields match the documented response.
- Lookup by client order id finds the order, and how long that takes.
- A cancel request returns 204, and how long it takes until the status is `canceled`.
- How fills appear in REST activities: execution ids and repeat-poll behaviour.
- Positions and cash after fills match our ledger, including any paper-simulated fees.

It cannot establish real-world fill quality, slippage or live-account behaviour.

## 11. The narrow permission required

You would write `config/paper_order_test_authorization.json` yourself (it does not exist; I never write it):

```json
{"schema": 1, "scope": "paper order mechanics, one supervised session",
 "plan": "docs/PAPER_MECHANICS_SESSION_PLAN.md", "plan_sha256": "<hash of this file at approval>",
 "account_ref": "df0ca3cbd37a", "host": "https://paper-api.alpaca.markets",
 "session_date": "<YYYY-MM-DD>", "window_et": "<start-end>", "symbol": "<instrument>",
 "order_types": ["<type/time in force, e.g. limit/day and, if a protective stop is approved, stop/day>"], "max_qty_per_order": "<n>", "max_position": "<n>", "max_open_orders": "<n>",
 "max_entry_orders": "<n>", "max_cleanup_orders": "<n>", "max_cancels": "<n>", "max_notional": "<dollars>", "test_loss_limit": "<dollars>",
 "max_unprotected_seconds": "<s>", "stop_distance_pct": "<% below the average fill>",
 "entry_cutoff_et": "<HH:MM, inside the window>", "max_quote_age_seconds": "<s>",
 "authorized_by": "<you>", "authorized_utc": "<time>", "expires_utc": "<end of window>"}
```

**Bound fields (2026-11-16):** `stop_distance_pct`, `entry_cutoff_et` and `max_quote_age_seconds` are required. The
runner refuses every write unless its own settings equal them, so the file you write confirms the effective protective
stop distance, entry cutoff and maximum quote age. Your recorded choices (decision sheet) are 1, 11:15 and 5.

**What it permits:**
- `ORDER_SUBMISSION_ENABLED=true` and `TRADING_MODE=paper` in **one** test process's environment, for that window
  only;
- the section 4 actions, nothing else.

**What it does not permit:** any strategy, any other account or host, any other day, live trading, or changes to the dry
run or the risk limits.

## 12. Remaining decisions

| # | Decision | Status |
|---|---|---|
| S1 | Fill in the section 2 blanks (one sheet: `docs/PAPER_TEST_DECISION_SHEET.md`) | open |
| S2 | Confirm the intended account | **done 2026-11-12 (identification only)** |
| S3 | Approve building the paper network transport and session runner (no orders) | open |
| S4 | Milestone 1 accepted: five consecutive PASS sessions | not met: stored reports 11-11 PASS, 11-12 INCOMPLETE (streak reset); authoritative count from the acceptance command |
| S5 | A test day on which the dry run is not started (after acceptance) | open |
| S6 | Write the authorization file (section 11) for that day | open |
| A1-A6 | Execution-policy values (`docs/PAPER_TEST_DECISION_SHEET.md`) | open |
