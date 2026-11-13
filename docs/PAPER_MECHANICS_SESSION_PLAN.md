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
| 0 | Preflight (`session_preflight`), read-only, **10 checks**: paper host; confirmed account; account ACTIVE, unblocked and matching; account flat; market open; kill switch off; Milestone 1 accepted; execution policy approved; **session limits set**; write permission for this one process. | Any failure: stop, nothing sent |
| 1 | Order 1: buy, resting limit below the market (section 2 bound), `day`. Ledger first, deterministic client order id. | Acknowledgement recorded. An acknowledgement is not a fill. |
| 2 | Look it up by client order id; list open orders. | Visible; lookup delay measured |
| 3 | Cancel request for order 1 (DELETE). Poll until `canceled`. | A request is not a confirmation; time to confirmation measured |
| 4 | Order 2: buy, marketable limit within the bound. | Fill via REST activities; execution id recorded once across repeated polls |
| 5 | Order 3: sell the position, marketable limit within the bound (`exit_position`). | Fill; position 0 |
| 6 | **Only if order 3 has not filled within `____` s:** cancel it, wait for confirmation, then one contingency exit within the bound against a fresh quote, **if the order budget allows**. | Position 0, or escalation to the owner |
| 7 | Final reconciliation: orders, fills, position and cash against the broker. Write permission returns to off. | Section 7 |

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

- **Protection:** as written in section 8, no broker-side protective stop (a stop-protected variant is proposed in
  the decision sheet, not approved).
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

- **No protective stop.** A stop next to the planned exit would trigger the wash-trade rule, an edge case already
  modelled offline. Broker-side stops (bracket legs, stop after fill) would be a separate, later session.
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
| Session runner (`trading/paper_adapter/session.py`, `python -m trading.paper_adapter check\|observe\|run`) | **built and tested OFFLINE 2026-11-12** (item 16): authorization, plan hash, window and expiry, owner settings, account identity and the order guard before every write; kill switch before entries; read-only observation never stops; never run |
| Written authorization | **not given** (S6) |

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
 "max_unprotected_seconds": "<s>", "authorized_by": "<you>", "authorized_utc": "<time>", "expires_utc": "<end of window>"}
```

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
