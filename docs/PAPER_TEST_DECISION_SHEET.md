# Supervised paper-order test: fill-in decision sheet (BLANK; nothing approved)

**Updated 2026-11-12.** This replaces the 2026-11-11 version, which is kept in git history. It is the **one** place to
write your choices for the supervised paper test. Every value is blank (`____`). Claude never fills in or approves a
value.

**How your answers are used:** each field is an existing configuration field, either
- the execution policy, `trading/execution_lab/policy.py` (decision ids A1-A6), or
- the session limits, `trading/execution_lab/session_limits.py` (decision S1), or
- the authorization file you write yourself, `config/paper_order_test_authorization.json` (template in
  `docs/PAPER_MECHANICS_SESSION_PLAN.md` section 11).

**Rules that do not need a value:**
- **A blank stays blank and blocks.** An unset field blocks the action it governs. The software never picks a default.
- **No strategy:** the test sends scripted test orders only.
- **Not reliable for slippage:** paper fills cannot establish real-world slippage.

## Already approved (shown separately; not changed by this sheet)

| What | Value | Approved for |
|---|---|---|
| Owner risk baseline `OWNER_BASELINE_2026_11_03` | $100,000 start, 0.10% risk per trade incl. costs, 0.50% daily loss, 3% drawdown halt, 5% notional per position, 10% gross exposure, 2 positions, no leverage | **Simulation and experiments only.** It is the outer ceiling; the paper-test values below must not loosen it. It is not a paper-test limit. |
| Intended paper account | reference `df0ca3cbd37a` (account number ending 4KLR) | **Identification only** (2026-11-12). No policy, no networking, no orders. |
| P0 sequencing | paper-order mechanics may be developed before a strategy is approved | Sequencing only. No order submission. |
| Paper and data hosts only; read-only client | `paper-api.alpaca.markets`, `data.alpaca.markets` | Standing project rule. Live trading is technically unavailable. |

Everything below is a **new decision**.

---

## 1. Instrument and maximum exposure

| Field (where it lives) | Your value | What it means in plain language | If left blank |
|---|---|---|---|
| `symbol` (authorization file) | `____` | The one stock or fund the test may trade. | No order can be authorized |
| `max_shares_per_order` (policy, A1) | `____` shares | The largest single buy order. | Every entry blocked |
| `max_notional_per_order` (policy, A1) | $`____` | The largest single buy order in dollars (shares × price). | Every entry blocked |
| `max_position_shares` (session limits, S1) | `____` shares | The most shares you may hold at any moment. Orders still working count as if filled. | Every entry blocked |
| `max_gross_notional` (session limits, S1) | $`____` | The most money exposed at once: held shares plus working buy orders. | Every entry blocked |
| `max_open_orders` (session limits, S1) | `____` | The most orders working at Alpaca at the same time. Orders whose outcome is unknown count. | Every entry blocked |

## 2. Test-loss limit

| Field | Your value | What it means | If left blank |
|---|---|---|---|
| `test_loss_limit` (session limits, S1) | $`____` | When the paper loss reaches this amount (realized plus current marked value, fees included), the session stops: no new entries; working entries are asked to cancel. Selling what is held follows section 4. | Every entry blocked |

**Fixed behaviour:**
- If the loss cannot be measured (a held position has no current price), new entries are blocked.
- An unmeasurable loss does not trigger the stop by itself.

## 3. Entry and protection behaviour

| Field | Your value | What it means | If left blank |
|---|---|---|---|
| `order_type` (policy, A2) | `____` (only `limit` is supported) | A limit order sets the worst price you accept. | Every entry blocked |
| `time_in_force` (policy, A2) | `____` (`day`, `ioc` or `fok`) | How long an order may wait: `day` = until the close; `ioc` = fill what you can now, cancel the rest; `fok` = all at once or nothing. `day` leaves partly filled remainders working the longest. | Every entry blocked |
| `protection_method` (policy, A2) | `____` (`bracket` or `stop_after_fill`) | How filled shares get a stop order at Alpaca. `bracket`: the stop is attached but stays inactive until the buy is **completely** filled. `stop_after_fill`: a separate stop is sent after the buy is final. | Every entry and every protective stop blocked |
| `max_unprotected_seconds` (policy, A3) | `____` s | An **escalation threshold**, not a guaranteed maximum. When filled shares have been without an active stop for longer than this, new entries are blocked and you are alerted. The exposure itself continues until a protective stop or an exit is **confirmed** by Alpaca. | Every entry blocked |
| `unprotected_exceeded_action` (policy, A3) | `____` (`block_and_alert`; `close_exposure` is **not implemented**) | What happens when that time is exceeded. | Every entry blocked |
| Limit-price bound (authorization file / session runner) | `____` % | How far through the quote a buy or sell may be priced. | No runner can send it (the runner is not built) |
| Resting-order offset (session runner) | `____` % below the last trade | The price of the deliberately unfillable first order. | Same |

## 4. Emergency action and escalation

| Field | Your value | What it means | If left blank |
|---|---|---|---|
| `emergency_exposure_action` (policy, A6) | `____` (`leave_for_owner`; `close_exposure` is **not implemented**) | After an emergency stop, what happens to shares still held. With `leave_for_owner`, you close them yourself in Alpaca's dashboard. | The stop report says "UNSET: owner decision A6"; nothing is sold |
| `unknown_escalation_seconds` (policy, A4) | `____` s | When an order whose outcome is unknown is escalated to you. Until then it is looked up by its client order id, never resent. | It stays on the attention list with "escalation time UNSET" |
| `cancel_confirm_timeout_seconds` (policy, A5) | `____` s | How long to wait for Alpaca to confirm a cancellation before re-reading the order and escalating. A request is not a confirmation. | Same |
| Reset authority (A7, written answer) | `____` | Who may clear an emergency stop or kill switch, and after what. Proposed rule (the dry run's): you only, with a written reason, after a clean reconciliation. | Stops stay on |
| Manual activity (A8, written answer) | `____` | Whether you promise not to trade this account by hand during the test. Any foreign order or position is reported and blocks entries either way. | Same |

## 5. Entry budget and reserved cleanup capacity

These are **separate** budgets, so an entry can never use capacity needed to clean it up (defect fixed 2026-11-12).

| Field | Your value | What it means | If left blank |
|---|---|---|---|
| `max_orders_per_session` (policy, A1): **entry budget** | `____` | The most buy orders (entries) in the session. Refused entries count too. | Every entry blocked |
| `max_cleanup_orders` (session limits, S1): **reserved** | `____` | The most risk-reducing orders (sells to exit, protective stops). Entries can never use these. | Entries blocked; exits and stops are **not** blocked by a blank |
| `max_cancel_requests` (session limits, S1): **reserved** | `____` | The most cancellation requests, planned or emergency. | Same |

**How the reserve works** (enforced in code, so you can size the numbers):
- Before every entry, enough cleanup capacity must remain to cancel and exit **everything** that could still be open,
  including the new entry. That covers orders partly filled, orders with an unknown outcome, and orders whose
  cancellation is still pending.
- **Reserve per entry with `stop_after_fill`:** 1 exit + 1 protective stop (2 cleanup orders), and 1 cancel of the
  entry + 1 cancel of the stop before exiting (2 cancels).
- **Reserve per entry with `bracket`:** 1 exit (1 cleanup order), and 1 cancel of the entry + 1 cancel of the stop leg
  (2 cancels).
- Exits are reserved once per symbol.
- **Not reserved:** retries. If an exit does not fill and must be cancelled and re-sent, it uses whatever spare
  capacity you allowed. When none is left, the action is refused, recorded, and escalated to you; the remaining shares
  are reported as **unresolved**, never as resolved.
- How many retries to allow is your choice (the size of the two cleanup budgets above); the software does not choose
  it.
- **The scripted test's own planned writes** (`docs/PAPER_MECHANICS_SESSION_PLAN.md` section 4):
  - 2 entries;
  - 1 planned exit and 1 contingency exit;
  - 1 planned cancel, 1 contingency cancel, plus any protective stops.
  - Your budgets must cover these **and** the reserve, or the runner will refuse the step that does not fit.

## 6. Test window and owner supervision

| Field | Your value | What it means | If left blank |
|---|---|---|---|
| `session_date` (authorization file) | `____` | The one trading day the test may run: after Milestone 1 is accepted, on a day the dry run is not started. | No test |
| `window_et` (authorization file) | `____` to `____` ET | The minutes in which orders may be sent. After the end, only cleanup. | No test |
| `expires_utc` (authorization file) | `____` | When the permission ends, whatever happened. | No test |
| Owner present for the whole window | `____` (yes/no) | With `leave_for_owner` and no automatic selling, someone must be able to act in Alpaca's dashboard. | The test should not run |
| `authorized_by`, `authorized_utc`, `plan_sha256` | `____` | Your written authorization, tied to the exact plan text. Only you write this file. | No test |

---

## Open inconsistencies to resolve before approval (flagged 2026-11-12; nothing implemented for them)

1. **`max_open_orders = 1` is untested.** Claude suggested 1 but simulated the stop-protected sequence only with 2. The
   stop and the exit should never be live together (the exit needs the share freed by a confirmed stop cancel), but
   that is reasoning, not a test result.
2. **"Every order is limit" conflicts with a protective stop.** The plan's section 2 allows limit orders only. A stop
   (`stop_after_fill`) is a `stop` order. Either allow one stop order type explicitly for protection, or run the test
   without protection, labelled as unprotected.
3. **Manual emergency cleanup needs an explicit exception to "no manual trading" (A8).** With `leave_for_owner` you
   close positions yourself, which is manual trading. The rule must say: no manual trading **except** owner emergency
   cleanup, which is recorded and then reconciled.
4. **Permission expiry does not make orders or positions disappear.** When `expires_utc` passes, no new orders may be
   sent, but anything still open at Alpaca stays open. It must be cancelled, closed or reconciled and reported as
   unresolved until it is. Expiry is never evidence that exposure ended.

**Also unresolved (broker behaviour):** whether a paper partial fill of a whole-share order can be **fractional** is
UNKNOWN. Alpaca's paper-trading page says only that fillable orders "receive partial fills for a random size 10% of the
time". Since 2026-11-12 the software records any reported quantity exactly. A fractional quantity blocks entries and is
escalated; protection and exits are refused for the fractional part. Partial-fill handling stays in place either way.

**What happens after you fill this in:** I record nothing until you say so in writing. Then:
- (1) the values go into the policy and session limits, as an owner-approved change in their own commit;
- (2) building the paper network transport and session runner still needs decision **S3**;
- (3) the authorization file is yours alone to write.

Strategy research is a **separate**, unresolved requirement (`docs/RELEASE_CHECKLIST.md` ST1-ST6). This test proves
nothing about any strategy.
