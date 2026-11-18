"""Session limits for one supervised paper session: position, open orders, exposure, test loss, and the RESERVED cleanup
capacity (risk-reducing orders and cancellation requests).

OFFLINE ONLY. Nothing here enables order submission. Every value is UNSET until the owner chooses it (paper-test
decision S1 in docs/PAPER_MECHANICS_SESSION_PLAN.md); nothing here chooses a limit.

Budgets are SEPARATE, so an entry can never use capacity needed to clean it up:
- **Entry budget:** the existing execution-policy field `max_orders_per_session` (decision A1) counts entry intents.
  Entries never draw on the cleanup budgets below.
- **Cleanup orders:** `max_cleanup_orders` counts exits and protective stops we send. Only risk-reducing orders use it.
- **Cancellation requests:** `max_cancel_requests` counts every cancellation request that may have reached the broker
  (requested, rejected, or failed in transit), planned or emergency.
- **Reserve check before every entry:** after the entry, enough cleanup capacity must remain to clean up EVERYTHING
  that could still be open, conservatively:
    * one cancel for every working entry (accepted, partially filled, or UNKNOWN outcome; a CANCEL_PENDING order already
      has its request, and an unconfirmed cancellation is re-read, never re-requested), plus one for the new entry;
    * one exit order for every symbol that holds shares or has a working entry, plus the new entry's symbol;
    * protection overhead from the policy's protection method (`stop_after_fill`: one protective order and one cancel
      to free the shares before the exit; `bracket`: one cancel of the broker's stop leg), for every entry not yet
      protected, plus the new entry.
  Partial fills and cancel/fill races are covered because a working or partly filled entry is counted for BOTH a cancel
  and an exit. Retries beyond one exit per symbol (for example an exit that never fills) are NOT reserved: they draw on
  whatever capacity remains, and when none remains the action is refused and escalated. How many retries to allow is an
  owner choice (the size of `max_cleanup_orders`), not a software default.

How the limits act (all state comes from the ledger, so a fresh process after a restart sees the same totals):
- **New entries:** every field must be set; an unset field BLOCKS the entry. Checked when the entry is validated and
  again immediately before it is sent.
- **Test-loss limit:** loss = starting cash minus equity (realized plus marked, fees included). A held position without a
  mark makes the loss UNMEASURABLE, which blocks entries (fail closed) but is not itself a breach.
- **Breach = stop condition:** `Lab.enforce_session_limits` records the emergency stop once (entries blocked, working
  entries asked to cancel). Remaining exposure stays the owner's decision A6; nothing here liquidates.
- **Risk-reducing writes** (exit, protective stop, cancel) are never blocked by unset values or by the loss limit. They
  are bounded by the cleanup budgets: an action beyond them is refused, recorded and ESCALATED TO THE OWNER, and the
  exposure is reported as unresolved, never as resolved.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

from trading.execution_lab import ledger as L

DECISION = "S1"
# field -> plain-language meaning (owner decision S1)
MEANING = {
    "max_position_shares": "largest position at any moment, in shares (pending entries included)",
    "max_open_orders": "most orders working at the broker at once (UNKNOWN outcomes included)",
    "max_gross_notional": "largest total exposure in dollars (held value plus pending entries)",
    "test_loss_limit": "loss in dollars (realized plus marked, fees included) at which the session stops",
    "max_cleanup_orders": "most risk-reducing orders (exits and protective stops) in the session; entries cannot use them",
    "max_cancel_requests": "most cancellation requests in the session (planned and emergency)",
}
CANCEL_KINDS = ("cancel_requested", "cancel_rejected", "cancel_request_failed")
# protection overhead per unprotected entry: (cleanup orders, cancels)
PROTECTION_OVERHEAD = {"stop_after_fill": (1, 1), "bracket": (0, 1), None: (0, 0)}


@dataclass(frozen=True)
class SessionLimits:
    max_position_shares: int | None = None
    max_open_orders: int | None = None
    max_gross_notional: float | None = None
    test_loss_limit: float | None = None
    max_cleanup_orders: int | None = None
    max_cancel_requests: int | None = None
    label: str = "UNSET"

    def missing(self) -> list[str]:
        return [f.name for f in fields(self) if f.name in MEANING and getattr(self, f.name) is None]

    def invalid(self) -> list[str]:
        return [f"{f.name}={getattr(self, f.name)!r} must be positive" for f in fields(self)
                if f.name in MEANING and getattr(self, f.name) is not None and not getattr(self, f.name) > 0]

    def table(self) -> list[dict]:
        return [{"field": k, "decision": DECISION, "meaning": m, "value": getattr(self, k),
                 "status": "UNSET" if getattr(self, k) is None else self.label} for k, m in MEANING.items()]


UNSET_LIMITS = SessionLimits()    # nothing approved: every field None

# Owner choices recorded in docs/PAPER_TEST_DECISION_SHEET.md (item 17). Permits nothing by itself.
APPROVED_LIMITS = SessionLimits(
    max_position_shares=1, max_open_orders=1, max_gross_notional=1_000.0,   # group 1, 2026-11-12
    test_loss_limit=5.0,                       # group 2, 2026-11-12: a trigger, not a guaranteed maximum loss
    max_cleanup_orders=3, max_cancel_requests=3,                             # group 4, 2026-11-12
    label="APPROVED (owner, recorded 2026-11-12; item 17)")


def describe_missing(names: list[str]) -> list[str]:
    return [f"SESSION LIMIT UNSET: {n} ({MEANING[n]}; owner decision {DECISION})" for n in names]


# ---------------------------------------------------------------- measurements (derived from the ledger state only)

def measure(st: dict, events: list[dict], start_cash: float) -> dict:
    orders = st["orders"].values()
    unmarked = [s for s, v in st["positions"].items() if v["value"] is None]
    pos_by_symbol: dict[str, int] = {}
    for s, v in st["positions"].items():
        pos_by_symbol[s] = pos_by_symbol.get(s, 0) + abs(v["qty"])
    for p in st["pending_entries"]:
        sym = st["orders"][p["order_id"]].symbol
        pos_by_symbol[sym] = pos_by_symbol.get(sym, 0) + p["qty"]
    return {
        # orders WE asked the broker to accept (a submit_requested event exists, whatever happened next); broker-created
        # bracket legs are not counted as sent, but a working leg counts as an open order
        "cleanup_orders_sent": sum(1 for o in orders if o.submit_attempts > 0 and o.purpose in ("exit", "protect")),
        "entries_sent": sum(1 for o in orders if o.submit_attempts > 0 and o.purpose == "entry"),
        "open_orders": sum(1 for o in orders if o.state in L.LIVE),
        "cancel_requests": sum(1 for e in events if e["kind"] in CANCEL_KINDS),
        "position_with_pending": pos_by_symbol,
        "gross_exposure": st["gross_exposure"],
        "loss": None if unmarked else round(start_cash - st["equity"], 6),
        "unmarked_positions": unmarked,
    }


def cleanup_need(st: dict, new_symbol: str | None = None, protection_method: str | None = None) -> dict:
    """Conservative cleanup capacity needed to cancel and exit everything that could still be open (plus a new entry)."""
    orders = st["orders"].values()
    held = {s for s, v in st["positions"].items() if v["qty"]}
    working = [o for o in orders if o.purpose == "entry" and o.state in L.LIVE]
    needs_cancel = [o for o in working if o.state != L.CANCEL_PENDING]
    protected_parents = {o.order_id.split(":stop")[0] for o in orders if o.purpose == "protect" and o.submit_attempts > 0}
    exposed = [o for o in orders if o.purpose == "entry" and (o.state in L.LIVE or (o.filled_qty > 0 and o.symbol in held))]
    unprotected = [o for o in exposed if o.order_id not in protected_parents]
    live_protect = [o for o in orders if o.purpose == "protect" and o.state in L.LIVE and o.state != L.CANCEL_PENDING]
    symbols = held | {o.symbol for o in working} | ({new_symbol} if new_symbol else set())
    p_orders, p_cancels = PROTECTION_OVERHEAD.get(protection_method, (0, 0))
    n_unprot = len(unprotected) + (1 if new_symbol else 0)
    return {"exit_orders": len(symbols), "protect_orders": p_orders * n_unprot,
            "cleanup_orders": len(symbols) + p_orders * n_unprot,
            "cancels": len(needs_cancel) + (1 if new_symbol else 0) + len(live_protect) + p_cancels * n_unprot,
            "symbols": sorted(symbols), "working_entries": [o.order_id for o in working]}


# ---------------------------------------------------------------- checks

def entry_reasons(st: dict, events: list[dict], lim: SessionLimits, start_cash: float, symbol: str, qty: int,
                  ref_price: float, protection_method: str | None = None) -> list[str]:
    """Reasons a new entry may NOT be sent under the session limits (empty = these limits allow it)."""
    reasons = describe_missing(lim.missing()) + [f"SESSION LIMIT INVALID: {x}" for x in lim.invalid()]
    if reasons:
        return reasons
    m = measure(st, events, start_cash)
    if m["position_with_pending"].get(symbol, 0) + qty > lim.max_position_shares:
        reasons.append(f"SESSION LIMIT: position {m['position_with_pending'].get(symbol, 0)} + {qty} {symbol} shares > "
                       f"max_position_shares {lim.max_position_shares} ({lim.label})")
    if m["open_orders"] + 1 > lim.max_open_orders:
        reasons.append(f"SESSION LIMIT: {m['open_orders']} open order(s) + 1 > max_open_orders {lim.max_open_orders}")
    if m["gross_exposure"] + qty * ref_price > lim.max_gross_notional:
        reasons.append(f"SESSION LIMIT: exposure {m['gross_exposure']:.2f} + {qty * ref_price:.2f} > max_gross_notional "
                       f"{lim.max_gross_notional} ({lim.label})")
    need = cleanup_need(st, symbol, protection_method)
    left_orders = lim.max_cleanup_orders - m["cleanup_orders_sent"]
    left_cancels = lim.max_cancel_requests - m["cancel_requests"]
    if need["cleanup_orders"] > left_orders or need["cancels"] > left_cancels:
        reasons.append(f"RESERVED CLEANUP CAPACITY: after this entry, cleaning up could need {need['cleanup_orders']} "
                       f"risk-reducing order(s) and {need['cancels']} cancellation(s); only {left_orders} of "
                       f"max_cleanup_orders and {left_cancels} of max_cancel_requests remain")
    if m["loss"] is None:
        reasons.append("TEST LOSS UNMEASURABLE: no mark for held position(s) "
                       f"{', '.join(m['unmarked_positions'])} (entries blocked, fail closed)")
    elif m["loss"] >= lim.test_loss_limit:
        reasons.append(f"TEST-LOSS LIMIT REACHED: loss {m['loss']:.2f} >= {lim.test_loss_limit} ({lim.label})")
    return reasons


def budget_reasons(st: dict, events: list[dict], lim: SessionLimits, start_cash: float, action: str) -> list[str]:
    """For a risk-REDUCING broker write ('order' = exit or protective stop, 'cancel'): only the cleanup budgets apply.
    An unset budget does not block it; a used-up budget refuses it and escalates to the owner."""
    m = measure(st, events, start_cash)
    if action == "cancel":
        cap, used, name = lim.max_cancel_requests, m["cancel_requests"], "max_cancel_requests"
    else:
        cap, used, name = lim.max_cleanup_orders, m["cleanup_orders_sent"], "max_cleanup_orders"
    if cap is not None and used + 1 > cap:
        return [f"AUTHORIZED BUDGET EXHAUSTED: {used} of {name} {cap} used; this risk-reducing {action} is refused and "
                "ESCALATED TO THE OWNER; any remaining exposure stays UNRESOLVED (software never exceeds the written "
                "authorization)"]
    return []


def breaches(st: dict, events: list[dict], lim: SessionLimits, start_cash: float) -> list[str]:
    """Stop conditions that hold now. Unset fields and an unmeasurable loss are not breaches (entries are already
    blocked by them)."""
    m, out = measure(st, events, start_cash), []
    if lim.max_position_shares is not None:
        for s, q in m["position_with_pending"].items():
            if q > lim.max_position_shares:
                out.append(f"position {q} {s} shares > max_position_shares {lim.max_position_shares}")
    if lim.max_open_orders is not None and m["open_orders"] > lim.max_open_orders:
        out.append(f"{m['open_orders']} open orders > max_open_orders {lim.max_open_orders}")
    if lim.max_gross_notional is not None and m["gross_exposure"] > lim.max_gross_notional:
        out.append(f"exposure {m['gross_exposure']:.2f} > max_gross_notional {lim.max_gross_notional}")
    if lim.test_loss_limit is not None and m["loss"] is not None and m["loss"] >= lim.test_loss_limit:
        out.append(f"test-loss limit reached: loss {m['loss']:.2f} >= {lim.test_loss_limit}")
    if lim.max_cleanup_orders is not None and m["cleanup_orders_sent"] > lim.max_cleanup_orders:
        out.append(f"{m['cleanup_orders_sent']} cleanup orders sent > max_cleanup_orders {lim.max_cleanup_orders}")
    if lim.max_cancel_requests is not None and m["cancel_requests"] > lim.max_cancel_requests:
        out.append(f"{m['cancel_requests']} cancel requests > max_cancel_requests {lim.max_cancel_requests}")
    return out
