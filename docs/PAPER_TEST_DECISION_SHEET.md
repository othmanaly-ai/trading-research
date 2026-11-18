# Supervised paper-order test: fill-in decision sheet (BLANK; nothing approved)

*Note added 2026-11-17: "BLANK" describes the fill-in tables below (sections 1-6), which stay blank. The owner's
written choices are recorded separately under "Owner choices recorded so far" with their original dates; none is in
code, policy or an authorization yet (item 17, S6).*

*Item 17 recorded 2026-11-17 (owner approval of the reviewed patch): these values are now the code's settings (`trading/execution_lab/policy.py` `APPROVED`, `trading/execution_lab/session_limits.py` `APPROVED_LIMITS`, `trading/paper_adapter/session.py` `APPROVED_SETTINGS`). They authorize no order: the test date, window, expiry and written authorization (S6) stay unset, and order submission stays disabled.*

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

## Owner choices recorded so far (written choices only; NOT in code, policy or any authorization)

*Item 17 recorded 2026-11-17 (owner approval of the reviewed patch): these values are now the code's settings (`trading/execution_lab/policy.py` `APPROVED`, `trading/execution_lab/session_limits.py` `APPROVED_LIMITS`, `trading/paper_adapter/session.py` `APPROVED_SETTINGS`). They authorize no order: the test date, window, expiry and written authorization (S6) stay unset, and order submission stays disabled.*

These are the owner's answers, one group at a time. They become active only through a separate owner-approved change
that records them in the policy and session limits (approval-sheet item 17), and they permit nothing on their own.

| Group | Field | Owner's choice | Recorded |
|---|---|---|---|
| 1 | `symbol` | SPY | 2026-11-12, owner: "Accept group 1" |
| 1 | `max_shares_per_order` | 1 | same |
| 1 | `max_position_shares` | 1 | same |
| 1 | `max_open_orders` | 1 | same |
| 1 | `max_notional_per_order` and `max_gross_notional` | $1,000 (the recommended reference) | same |
| 2 | `test_loss_limit` | **$5**: realized plus unrealized (marked) P&L, including modeled or reported fees, as specified in `trading/execution_lab/session_limits.py` | 2026-11-12, owner: "I approve a $5 test-loss trigger … as specified" |

**Owner's stated understanding for group 2:**
- $5 is a **trigger, not a guaranteed maximum loss**.
- It does **not** authorize automatic liquidation.
- When reached, the software blocks new entries and records an emergency stop. Closing what is held stays with the
  owner (`leave_for_owner`), so the final loss can exceed $5.
- A $5 loss is not by itself evidence of an abnormal event: ordinary price moves can reach it.

**Note on the $1,000 cap:**
- SPY's latest recorded close was **$757.16**: IEX feed, 2026-11-12 15:59 ET, read from the monitor's local records only
  to check this cap.
- If one share costs more than $1,000 on the test day, every buy is refused before anything is sent.

### Group 3: protection and emergency handling (owner choices, 2026-11-12)

Owner: "I approve the proposed group 3 settings … I understand these thresholds do not guarantee a maximum loss or
exposure duration."

| Field | Owner's choice |
|---|---|
| `protection_method` | `stop_after_fill`, a **real** stop actually placed |
| Stop distance | **1% below the fill** (see the status note below: the code does not yet implement "below the fill") *(Superseded 2026-11-16: implemented and tested OFFLINE; see "Status of the four blocking issues".)* |
| Order types | entries and planned exits `limit/day`; the protective order `stop/day` |
| `max_unprotected_seconds` / `unprotected_exceeded_action` | 60 s / `block_and_alert`: an escalation threshold, not a maximum duration |
| `emergency_exposure_action` | `leave_for_owner`, keeping any existing protective stop in place |
| `unknown_escalation_seconds` | 120 s |
| `cancel_confirm_timeout_seconds` | 60 s |
| Reset authority (A7) | the owner only, with a written reason, after a clean reconciliation |
| Manual activity (A8) | no manual trading in this account during the window, **except documented emergency cleanup** |

**Owner cleanup procedure** (corrected; never assume a cancellation succeeded):
1. For every order the session lists as working, pending cancellation or uncertain, **confirm its actual status** in
   Alpaca's paper dashboard: cancelled, filled, partly filled or still working.
2. **Reconcile:** the outstanding orders and the remaining share quantity, against the session's report.
3. **Only then decide** whether a manual exit is still needed. Account for anything still working, including the
   protective stop, so that two sells cannot both fill.
4. **Record the action;** then run read-only reconciliation (`python -m trading.paper_adapter observe`, normal
   PowerShell only).

**Actual implementation status of the stop distance (checked 2026-11-12; nothing changed):**
- **The field exists:** `stop_distance_pct` in the runner's settings (`trading/paper_adapter/session.py`), blank. Blank
  refuses every write.
- **The reference price differs from the approved wording.**
  - The approval says "1% below the fill". The code places the stop 1% below the **buy's limit price**
    (`session.py` passes `limit × pct` as the stop distance; `lab.py` sets stop = limit price − distance).
  - With a 0.10% marketable-limit bound, the fill is at most about 0.10% below the limit, so the stop would land about
    0.90-1.00% below the fill.
  - **Making it "below the fill" is a small code change that needs its own approval.** It is NOT implemented.
  - *Superseded 2026-11-16: now implemented and tested OFFLINE (stop from the average fill); see "Status of the four
    blocking issues" below. This 2026-11-12 check is kept as recorded.*
- **No cross-check:** it is not part of the authorization file's fields, so the authorization does not confirm it.
- **Tested offline only** with a synthetic 1% value (the stop order is placed and cancelled). Its price level is not
  asserted by any test.

**BLOCKING ISSUE (owner, 2026-11-12): the stop price.**
- **The approved policy:** the stop is **1% below the actual fill price**, not below the entry limit.
- **Before any activation:**
  - the calculation must be corrected and tested;
  - the effective stop setting must be bound to the authorized configuration, so that the authorization file confirms
    it.
- **Until then** this blocks activation. Not started. *(Superseded 2026-11-16: implemented and tested OFFLINE; see "Status of the four blocking issues".)*

### Group 4: entry and cleanup budgets (owner choices, 2026-11-12)

Owner: "I approve group 4 … I understand exhaustion can leave a position and working exit unresolved, requiring my
intervention."

| Field | Owner's choice |
|---|---|
| `max_orders_per_session` (entry attempts; refused attempts count) | **2** |
| `max_cleanup_orders` (protective stop and exits; entries cannot use them) | **3** |
| `max_cancel_requests` (planned and emergency) | **3** |

**What these budgets mean:**
- With `stop_after_fill`, each entry reserves 2 cleanup orders and 2 cancels. These budgets allow the planned script
  plus **one** contingency exit (simulated offline with 1 open order).
- **On exhaustion:** the software sends nothing more. It lists the remaining position and every working order together
  and marks the session INCOMPLETE, not finished, flat or safe. Read-only observation continues.
- The owner then follows the reconciliation-first cleanup procedure in group 3.

### Group 5: test window and supervision (owner choices, 2026-11-12)

| Item | Owner's choice |
|---|---|
| `window_et` | **10:30-11:30 America/New_York** |
| New entries | **none from 11:15 onward** |
| Cleanup writes (cancels, protective stop, exits) | may continue **until 11:30**, within the remaining budgets |
| After expiry | **no writes**; read-only observation continues; anything open stays open at Alpaca and is the owner's (reconciliation-first procedure, group 3) |
| `session_date` | **left unset** until Milestone 1 acceptance is confirmed and the owner chooses a date |
| `expires_utc` | to be **calculated from that date's America/New_York time-zone rules** (11:30 ET is 16:30 UTC under standard time, 15:30 UTC under daylight time), never assumed |
| Supervision | the owner is present throughout and starts the session from a normal Windows PowerShell window |

**BLOCKING ISSUE: the 11:15 entry cutoff.**
- It is approved policy but **not implemented**. Today an entry could still be sent until 11:30.
- *Superseded 2026-11-16: now implemented and tested OFFLINE; see "Status of the four blocking issues" below.*
- Ending the whole window earlier is **not** equivalent: it would also end the cleanup time the owner approved.
- **Before activation:** a separate entry cutoff must be implemented and tested. It blocks new entries from 11:15 ET
  while cleanup writes stay allowed until 11:30 within budgets, and it must be bound to the authorized configuration.

**BLOCKING ISSUE: dry-run exclusion check.**
- A supervised paper session must not run while the Milestone 1 dry run is running, or on a day it is scheduled to run.
- **Why** (stated without assuming it is harmless):
  - Both use the same paper account. The dry run's broker-verified exposure checks would see the test's orders and
    position and record the day as failed.
  - Its records would mix with test activity.
  - A dry-run session that is meant to observe no exposure would no longer be a valid observation.
- Further interactions between two concurrent processes on one account have not been analysed. They are not assumed to
  be safe.
- **Required before activation** (for later implementation; not started):
  - **Before every write:** a check that no dry-run runner is alive and that no dry-run session is scheduled or recorded
    for that date. An unreadable state counts as "running" (fail closed).
  - **In the preflight:** the result shown, with its evidence.
- Today the runner only checks that Milestone 1 is accepted. *(Superseded 2026-11-16: implemented and tested OFFLINE; see "Status of the four blocking issues".)*

**BLOCKING ISSUE: quote freshness (found 2026-11-12 while documenting the script parameters).**
- **What the code does:** the runner's price source (`trading/paper_adapter/__main__.py`, `_quote_fn`) asks for the IEX
  quotes of the last 60 seconds, ONE page, oldest first, and uses the last record on that page.
- **Problems:**
  - It never checks the quote's timestamp (age).
  - When more than 10,000 quotes arrive in that minute, the last record on the page is **not** the newest; the
    client's "incomplete" flag is ignored.
  - Bid below ask is not checked (a locked or crossed quote is used as is).
- **Before activation:**
  - the newest quote must be obtained reliably;
  - its age must be checked against an approved maximum;
  - a locked, crossed, missing or stale quote must block the step (fail closed).

  Not started. *(Superseded 2026-11-16: implemented and tested OFFLINE; see "Status of the four blocking issues".)*
- **Also:** the quote is IEX only (one exchange), not the consolidated best quote. A limit priced from it can differ from
  the market-wide best price. How Alpaca's paper simulator fills against it is unverified.

### Script parameters (owner choices, 2026-11-12)

| Field | Owner's choice | Meaning |
|---|---|---|
| `limit_price_bound_pct` | **0.10** (% of the quote) | marketable buy limit = ask × 1.001; exit limit = bid × 0.999 |
| `resting_offset_pct` | **5** (% below the bid) | the first buy rests about 5% below the market; **unlikely** to fill before it is cancelled, but it can execute if the price falls to it |
| `fill_wait_seconds` | **10** (s) | how long the runner waits for a marketable buy or exit to fill before requesting a cancellation |

### Maximum quote age (owner choice, recorded 2026-11-13 02:46:17 UTC = 2026-11-12 21:46:17 ET)

| Field | Owner's choice | Provenance |
|---|---|---|
| `max_quote_age_seconds` | **5** (seconds) | Owner's explicit confirmation in the Claude Code conversation on 2026-11-12, recorded at the time shown above. Earlier, the owner reported approving it in another conversation. **That earlier approval could not be found** in this sheet or in any other session's transcript, so it is not relied on. This entry rests only on today's confirmation and is not backdated. |

**What it means and does not mean:**
- **Meaning:** a quote older than 5 seconds (measured against the broker's clock, or allowing for the measured clock
  offset) must block the step.
- **Not implemented yet:** this belongs to the quote-freshness blocking issue above, which is still NOT implemented.
  *Superseded 2026-11-16: now implemented and tested OFFLINE; see the status section below.*
- **Not an authorization:** it authorizes no trading and activates no setting.

Still unresolved: `session_date` (after Milestone 1 acceptance).

### Status of the four blocking issues (2026-11-16; the owner choices above are unchanged)

Each is now **implemented and tested OFFLINE** (synthetic fixtures, simulated paper API, `tests/test_paper_controls_completion.py`).
None is **tested against the paper broker**, and none is **authorized**: the values above are still not in code (item 17; *recorded in code 2026-11-17, see the note at the top*)
and no written authorization exists (S6).

| Blocking issue | What the code now does |
|---|---|
| Stop price | The protective stop is placed `stop_distance_pct` below the entry's **average fill price** from its recorded executions, rounded **down** to the cent (example: a fill at 100.01 with 1 % gives a stop at 99.00). A partly filled entry that can still fill, a pending cancellation, an unknown outcome or fills not fully recorded are refused. The authorization file must state `stop_distance_pct`, and it must equal the setting. |
| 11:15 entry cutoff | No new entry at or after `entry_cutoff_et` (America/New_York on the session date, converted with that date's rules: 11:15 ET = 15:15 UTC in summer, 16:15 UTC in winter). Cancels, the protective stop and exits continue until the window ends (11:30), within budgets and before expiry. The cutoff must lie inside the window and equal the authorization's `entry_cutoff_et`. |
| Dry-run exclusion | Before every paper write and in the preflight: a dry-run runner process, a run record, decisions or a report for the session date refuse the write; unreadable or ambiguous evidence refuses it. The project has no scheduler, so "scheduled" means started (a process or a record). Kept outside the frozen operations code. |
| Quote freshness | The newest quote from Alpaca's latest-quote endpoint; timestamp, bid, ask and both sizes required; bid strictly below ask; not stamped in the future; at most `max_quote_age_seconds` old, measured on the **broker's clock** (offset measured from GET /v2/clock). Checked when the price is set and **again immediately before the order is sent**. The authorization must state `max_quote_age_seconds`. Still IEX only. |

Also completed: a halted, finished, expired or restarted session with anything open keeps polling and reconciling
(read-only) until flat is verified or you press Ctrl+C, and its report says which.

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
| Limit-price bound (authorization file / session runner) | `____` % | How far through the quote a buy or sell may be priced. | No runner can send it (the runner is built and tested offline; a blank bound refuses every write) |
| Resting-order offset (session runner) | `____` % below the quote | How far below the current quote the first buy is priced, so that it is **unlikely** to fill before it is cancelled. It **can** execute if the price falls to it. | Same |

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
