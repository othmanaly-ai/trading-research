"""Supervised paper-order MECHANICS session runner (owner approval 2026-11-12, item 16: BUILD AND TEST OFFLINE ONLY).

It runs the script in docs/PAPER_MECHANICS_SESSION_PLAN.md section 4 for ONE supervised session. It is not a strategy,
it proves nothing about profitability, and it never runs on its own: the owner starts it, in a normal PowerShell
window, on the authorized day, while present.

Reused, not re-implemented: the execution core (`Lab`: append-only ledger, policy, session limits with reserved cleanup
capacity, unknown-outcome and restart handling, emergency stop), the Alpaca adapter, the session controls (kill switch
and paper-only account checks, preflight) and the owner-confirmed intended account.

Before EVERY broker write (`write_gate`, used as the adapter's guard and again by the transport), all of these must pass:
  the existing order-submission guard (TRADING_MODE=paper, ORDER_SUBMISSION_ENABLED=true in this process only) ·
  the owner's written authorization (present, complete, plan hash matching, authorized day, window, not expired) ·
  every owner setting set and equal to the authorization (including the stop distance, entry cutoff and maximum quote
  age) · the paper host · the answering account is the owner-confirmed one, ACTIVE and unblocked · no dry-run runner
  or dry-run session for the session date (dryrun_exclusion.py; unreadable = refused).
Each write is classified from its own order (entry, exit, protective stop, cancel); an unclassified write is refused.
- Entries additionally need the kill switch off and the entry cutoff (HH:MM ET) not yet reached; cleanup writes stay
  allowed until the window ends, within the budgets and before expiry.
- Entries and exits are priced from the newest quote (quotes.py): complete, bid below ask, not future-dated and at most
  the maximum age on the broker's clock, checked when priced AND again immediately before the order is sent.
- The protective stop is placed the approved percentage below the entry's AVERAGE FILL PRICE (lab.protect).
- Halted, finished or restarted sessions with anything open keep observing (read-only) until broker and ledger agree
  nothing is open or the owner stops it; the report says which.

OWNER SETTINGS (approval-sheet item 17): `APPROVED_SETTINGS`, the policy `APPROVED` and `APPROVED_SESSION_LIMITS` hold
the owner's recorded choices (docs/PAPER_TEST_DECISION_SHEET.md). They permit nothing by themselves: every write still
needs the written authorization (whose values must equal them), Milestone 1 acceptance, the dry-run exclusion and the
order-submission flags. `session_date` is not a setting here; it lives only in the owner's authorization.

Observation never stops: polling and reconciliation are GET-only and are never gated, so a refused write, an expired
window, the kill switch or an exhausted budget never hides outstanding exposure. The report is COMPLETE only when the
broker and the ledger agree that nothing is open; otherwise it lists everything still outstanding.
"""

from __future__ import annotations

import time as _time
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from trading.execution_lab import ledger as L
from trading.execution_lab import quantity as Q
from trading.execution_lab import session_limits as SL
from trading.execution_lab.fake_broker import BrokerUnavailable
from trading.execution_lab.intents import IntentSource
from trading.execution_lab.lab import Lab, LabConfig
from trading.execution_lab.policy import APPROVED, ExecutionPolicy, describe_missing
from trading.paper_adapter import authorization as AUTH
from trading.paper_adapter import dryrun_exclusion as DRX
from trading.paper_adapter import quotes as QT
from trading.paper_adapter.alpaca_orders import AlpacaPaperOrderAdapter
from trading.paper_adapter.controls import EntryControls, account_reasons, session_preflight

ET = ZoneInfo("America/New_York")
MECHANICS_SOURCE = IntentSource("mechanics_test", "paper-mechanics-test", "1",
                                "scripted mechanics-test orders under a written owner authorization; NOT a strategy")
REPORT_NOTE = ("A completed mechanics session shows only that order handling, cancellation, fills and reconciliation "
               "behaved as recorded in Alpaca's PAPER account. It says nothing about strategy profitability, real-world "
               "fills or slippage, and it is not readiness for live trading.")


@dataclass(frozen=True)
class TestSettings:
    """Owner choices for the scripted session that are not policy or session-limit fields (default: all UNSET).
    APPROVED_SETTINGS below holds the owner's recorded choices (approval-sheet item 17)."""
    symbol: str | None = None
    limit_price_bound_pct: float | None = None     # how far through the quote a marketable limit may be priced
    resting_offset_pct: float | None = None        # how far below the quote the deliberately unfillable buy rests
    stop_distance_pct: float | None = None         # protective stop distance below the AVERAGE FILL PRICE
    fill_wait_seconds: float | None = None         # how long to wait for a marketable order to fill
    entry_cutoff_et: str | None = None             # HH:MM America/New_York: no new entry at or after it
    max_quote_age_seconds: float | None = None     # a quote older than this (broker clock) may not price an order
    label: str = "UNSET"

    def missing(self) -> list[str]:
        return [f.name for f in fields(self) if f.name != "label" and getattr(self, f.name) is None]


# Owner choices recorded in docs/PAPER_TEST_DECISION_SHEET.md (item 17).
APPROVED_SETTINGS = TestSettings(
    symbol="SPY",                     # group 1, 2026-11-12
    limit_price_bound_pct=0.10,       # script parameters, 2026-11-12: buy limit = ask x 1.001, exit = bid x 0.999
    resting_offset_pct=5.0,           # script parameters, 2026-11-12: the first buy rests about 5% below the bid
    stop_distance_pct=1.0,            # group 3, 2026-11-12: 1% below the average fill price
    fill_wait_seconds=10.0,           # script parameters, 2026-11-12
    entry_cutoff_et="11:15",          # group 5, 2026-11-12: no new entry from 11:15 ET; cleanup until 11:30
    max_quote_age_seconds=5.0,        # recorded 2026-11-13 02:46:17 UTC (owner confirmation; see the sheet)
    label="APPROVED (owner, recorded 2026-11-12/13; item 17)")
APPROVED_SESSION_LIMITS = SL.APPROVED_LIMITS


class WriteRefused(Exception):
    """A broker write was refused before sending."""


class _Clock:
    """The execution core's clock over a real (or injected) time source."""

    def __init__(self, now_fn):
        self.now_fn = now_fn

    def now(self) -> datetime:
        return self.now_fn()

    def iso(self) -> str:
        return self.now_fn().astimezone(timezone.utc).isoformat(timespec="seconds")


def settings_reasons(policy: ExecutionPolicy, limits: SL.SessionLimits, settings: TestSettings,
                     auth: dict | None) -> list[str]:
    """Every unset or inconsistent owner setting (empty = all set and equal to the authorization)."""
    r = describe_missing(policy.missing("entry")) + [f"POLICY INVALID: {x}" for x in policy.invalid()]
    for f in ("unknown_escalation_seconds", "cancel_confirm_timeout_seconds", "emergency_exposure_action"):
        if getattr(policy, f) is None:
            r.append(f"POLICY UNSET: {f}")
    r += SL.describe_missing(limits.missing()) + [f"SESSION LIMIT INVALID: {x}" for x in limits.invalid()]
    r += [f"TEST SETTING UNSET: {f}" for f in settings.missing()]
    if auth:
        pairs = [("symbol", settings.symbol), ("max_qty_per_order", policy.max_shares_per_order),
                 ("max_position", limits.max_position_shares), ("max_open_orders", limits.max_open_orders),
                 ("max_entry_orders", policy.max_orders_per_session), ("max_cleanup_orders", limits.max_cleanup_orders),
                 ("max_cancels", limits.max_cancel_requests), ("max_notional", limits.max_gross_notional),
                 ("test_loss_limit", limits.test_loss_limit),
                 ("max_unprotected_seconds", policy.max_unprotected_seconds),
                 # bound 2026-11-16: the authorization confirms the effective stop, entry cutoff and quote age
                 ("stop_distance_pct", settings.stop_distance_pct), ("entry_cutoff_et", settings.entry_cutoff_et),
                 ("max_quote_age_seconds", settings.max_quote_age_seconds)]
        for k, v in pairs:
            if v is not None and auth.get(k) != v:
                r.append(f"AUTHORIZATION MISMATCH: {k} is {auth.get(k)!r} in the authorization but {v!r} in the settings")
        if policy.order_type and policy.time_in_force and f"{policy.order_type}/{policy.time_in_force}" not in auth.get(
                "order_types", []):
            r.append("AUTHORIZATION MISMATCH: order type/time in force not authorized")
        if policy.protection_method == "stop_after_fill" and "stop/" + str(policy.time_in_force) not in auth.get(
                "order_types", []):
            r.append("AUTHORIZATION MISMATCH: the protective stop order type is not authorized")
    return r


WRITE_KINDS = ("entry", "exit", "protect", "cancel")
PRICED_KINDS = ("entry", "exit")                    # limit prices come from a quote: the quote is rechecked at the write
OBSERVE_INTERVAL_S = 15.0       # implementation choice (not a risk value): about 6 read-only requests per cycle


class _ClassifiedAdapter(AlpacaPaperOrderAdapter):
    """The order adapter, telling the session's gate WHICH write it is about to send. The kind comes from the order
    itself (its recorded purpose and side), not from the caller's intention; an order that is none of the known kinds
    is refused."""

    def __init__(self, transport, session: "SupervisedPaperSession"):
        super().__init__(transport, guard=session.write_gate)
        self._session = session

    def submit(self, cid, symbol, side, qty, spec=None):
        with self._session.writing(self._session.classify(cid, side)):
            return super().submit(cid, symbol, side, qty, spec)

    def request_cancel(self, cid):
        with self._session.writing("cancel"):
            return super().request_cancel(cid)


class _Writing:
    def __init__(self, session, kind):
        self.session, self.kind = session, kind

    def __enter__(self):
        self.prev, self.session._write_kind = self.session._write_kind, self.kind

    def __exit__(self, *exc):
        self.session._write_kind = self.prev
        return False


class SupervisedPaperSession:
    def __init__(self, transport, ledger: L.Ledger, *, now_fn, intended: tuple[str | None, str], kill_reader,
                 acceptance_reader, quote_fn=None, policy: ExecutionPolicy = APPROVED,
                 limits: SL.SessionLimits = APPROVED_SESSION_LIMITS, settings: TestSettings = APPROVED_SETTINGS,
                 auth_path=AUTH.PATH, plan_path=AUTH.PLAN, guard=None, sleep_fn=_time.sleep, restart: bool = False,
                 start_cash: float | None = None, dryrun_evidence=None, observe_interval_s: float = OBSERVE_INTERVAL_S,
                 max_observe_cycles: int | None = None):
        """quote_fn() returns the raw newest quote record ({"t","bp","ap","bs","as"}) for settings.symbol.
        dryrun_evidence() returns {"snapshot": operations snapshot, "runner_processes": [pids] or None}; missing = every
        write refused. max_observe_cycles: None = keep observing until flat is verified or the owner stops it (tests set
        a bound)."""
        self.transport, self.ledger, self.now_fn = transport, ledger, now_fn
        self.intended_ref, self.intended_ev = intended
        self.kill_reader, self.acceptance_reader, self.quote_fn = kill_reader, acceptance_reader, quote_fn
        self.policy, self.limits, self.settings = policy, limits, settings
        self.auth_path, self.plan_path, self.sleep_fn, self.restart = auth_path, plan_path, sleep_fn, restart
        self.dryrun_evidence = dryrun_evidence
        self.observe_interval_s, self.max_observe_cycles = observe_interval_s, max_observe_cycles
        from trading.safety import require_order_submission_allowed
        self.guard = guard or require_order_submission_allowed
        self.clock = QT.ClockOffset()
        self._write_kind: str | None = None
        self._pricing: QT.Quote | None = None        # the validated quote that priced the order about to be sent
        self.observation: dict | None = None
        self.start_cash_problem = None
        cash = self._start_cash(start_cash)
        self.session_date = now_fn().astimezone(ET).date().isoformat()
        self.adapter = _ClassifiedAdapter(transport, self)
        self.lab = Lab(ledger, self.adapter, _Clock(now_fn),
                       LabConfig(start_cash=cash, strategy_version="paper-mechanics-test", session=self.session_date),
                       restart=restart, policy=policy, entry_controls=self._entry_controls(), session_limits=limits)
        self.notes: list[dict] = []

    def _entry_controls(self):
        base = EntryControls(self.transport, self.intended_ref, self.kill_reader)

        def controls() -> list[str]:          # at validation AND immediately before an entry is sent (execution core)
            auth, _ = AUTH.load(self.auth_path)
            return base() + AUTH.entry_cutoff_reasons(auth, self.now_fn(), self.settings.entry_cutoff_et)
        return controls

    # ---------------------------------------------------------------- write classification
    def writing(self, kind: str | None) -> _Writing:
        return _Writing(self, kind)

    def classify(self, cid: str, side: str) -> str | None:
        o = self.lab.state()["orders"].get(cid)
        if o is None:
            return None
        if o.purpose == "entry" and side == "buy":
            return "entry"
        if o.purpose in ("exit", "protect") and side == "sell":
            return o.purpose
        return None

    # ---------------------------------------------------------------- starting cash (recorded once, reused on restart)
    def _start_cash(self, given: float | None) -> float:
        rec = [e for e in self.ledger.events() if e["kind"] == "session_start"]
        if rec:
            return float(Q.qty(rec[0]["payload"]["start_cash"], "start_cash"))
        cash = given
        if cash is None:
            try:
                st, js = self.transport.request("GET", "/v2/account")
                cash = float(js["cash"]) if st == 200 and isinstance(js, dict) and js.get("cash") is not None else None
            except Exception as exc:
                self.start_cash_problem = f"START CASH UNKNOWN ({type(exc).__name__}): writes blocked"
                return 0.0
        if cash is None:
            self.start_cash_problem = "START CASH UNKNOWN: writes blocked"
            return 0.0
        self.ledger.append("session-start", self.now_fn().astimezone(timezone.utc).isoformat(timespec="seconds"),
                           "session_start", "local", {"start_cash": Q.text(Q.qty(cash, "start_cash")),
                                                      "note": "cash at session start (read-only GET /v2/account)"})
        return float(cash)

    # ---------------------------------------------------------------- the write gate (before EVERY broker write)
    def base_reasons(self) -> list[str]:
        """Checks for every write, whatever its kind (the order guard, authorization, settings, account, dry run)."""
        r = []
        try:
            self.guard()
        except Exception as exc:
            r.append(f"ORDER GUARD REFUSED: {exc}")
        auth, ar = AUTH.load(self.auth_path)
        r += ar
        if auth:
            r += AUTH.check(auth, self.now_fn(), self.intended_ref, self.plan_path)
        r += settings_reasons(self.policy, self.limits, self.settings, auth)
        if self.start_cash_problem:
            r.append(self.start_cash_problem)
        r += [x for x in account_reasons(self.transport, self.intended_ref) if not x.startswith("INTENDED ACCOUNT")]
        r += DRX.reasons(self.dryrun_evidence, self.session_date)
        return r

    def write_reasons(self, kind: str | None = "__current__") -> list[str]:
        """Every reason the write of this kind may not be sent NOW (empty = it may). Kinds: entry, exit, protect,
        cancel. Entries also need the entry cutoff not passed; entries and exits (priced from a quote) also need their
        pricing quote to be still valid at this moment. An unclassified write is refused."""
        kind = self._write_kind if kind == "__current__" else kind
        r = self.base_reasons()
        if kind not in WRITE_KINDS:
            return r + [f"UNCLASSIFIED WRITE ({kind!r}): refused (only entry, exit, protective stop or cancel)"]
        if kind == "entry":
            auth, _ = AUTH.load(self.auth_path)
            r += AUTH.entry_cutoff_reasons(auth, self.now_fn(), self.settings.entry_cutoff_et)
        if kind in PRICED_KINDS:
            r += [f"AT SEND TIME: {x}" for x in QT.check(self._pricing, self.settings.symbol,
                                                           self.clock.broker_now(self.now_fn()),
                                                           self.settings.max_quote_age_seconds)]
        return r

    def write_gate(self) -> None:
        r = self.write_reasons()
        if r:
            raise WriteRefused("; ".join(r))

    def _preflight_write_permission(self) -> None:
        r = self.base_reasons()
        if r:
            raise WriteRefused("; ".join(r))

    # ---------------------------------------------------------------- read-only parts (never gated)
    def preflight(self) -> dict:
        clock_r = self.clock.measure(self.transport, self.now_fn)
        drx_r, drx_ev = DRX.summary(self.dryrun_evidence, self.session_date)
        return session_preflight(self.transport, (self.intended_ref, self.intended_ev), self.kill_reader,
                                 self.acceptance_reader, self.policy, guard=self._preflight_write_permission,
                                 limits=self.limits,
                                 extra=[("broker clock offset measured (quote age is measured on the broker's clock)",
                                         clock_r, self.clock.evidence),
                                        ("no dry-run runner or dry-run session for the session date", drx_r, drx_ev)])

    def observe(self) -> dict:
        """Poll and reconcile (GET only). Runs whatever else is refused, so outstanding exposure stays visible."""
        p = self.lab.poll()
        rec = self.lab.reconcile()
        return {"poll": p, "reconcile_ok": rec.get("ok"), "attention": self.lab.attention()}

    def _kill_on(self) -> str | None:
        try:
            s = self.kill_reader()
            return f"KILL SWITCH ON: {s.reason}" if s.on else None
        except Exception as exc:
            return f"KILL SWITCH STATE UNKNOWN ({type(exc).__name__})"

    def _state(self, cid: str) -> str:
        return self.lab.state()["orders"][cid].state

    def _wait(self, cond, seconds: float) -> bool:
        deadline = self.now_fn().timestamp() + seconds
        while True:
            try:
                self.lab.poll()
            except BrokerUnavailable:
                pass
            if cond():
                return True
            if self.now_fn().timestamp() >= deadline:
                return False
            self.sleep_fn(1.0)

    def _quote(self, step: str) -> tuple[QT.Quote | None, list[str]]:
        """Fetch the newest quote and validate it now. A valid quote becomes the pricing quote that the write gate
        rechecks immediately before the order is sent."""
        self._pricing = None
        if not self.quote_fn:
            return None, ["QUOTE SOURCE NOT CONFIGURED"]
        try:
            raw = self.quote_fn()
        except Exception as exc:
            return None, [f"QUOTE UNAVAILABLE ({type(exc).__name__})"]
        q, r = QT.parse(self.settings.symbol, raw)
        r += QT.check(q, self.settings.symbol, self.clock.broker_now(self.now_fn()),
                      self.settings.max_quote_age_seconds) if q else []
        self._note("quote", for_step=step, quote=q.as_dict() if q else raw if isinstance(raw, dict) else None,
                   ok=not r, reasons=r)
        if r:
            return None, r
        self._pricing = q
        return q, []

    def _note(self, step: str, **kw) -> None:
        self.notes.append({"step": step, "at_utc": self.now_fn().astimezone(timezone.utc).isoformat(timespec="seconds"), **kw})

    def _halt(self, why: str) -> dict:
        """A stop condition: block new entries (recorded), ask working entries to cancel through the gate, keep
        observing. Remaining exposure is the owner's (policy A6); nothing is liquidated automatically."""
        self._note("halt", why=why)
        self._pricing = None                      # nothing priced is outstanding; a priced write would be refused
        self.lab.emergency_stop(why)
        try:
            self.observe()
        except Exception as exc:
            self._note("observe_failed", error=type(exc).__name__)
        return self.observe_until_resolved(f"halted: {why}")

    @staticmethod
    def _resolved(rep: dict) -> bool:
        return str(rep["status"]).startswith(("COMPLETE", "HALTED", "NOT STARTED"))

    def observe_until_resolved(self, why: str) -> dict:
        """Keep the read-only observation and reconciliation running while anything is open or uncertain. It never
        ends silently: it stops only when broker and ledger agree nothing is open, when the owner stops it (Ctrl+C), or
        at a test's cycle bound, and the report says which. It sends nothing itself; a write the execution core still
        attempts (an emergency cancel) goes through the gate and is refused after expiry."""
        rep = self.report()
        if self._resolved(rep):
            self.observation = {"cycles": 0, "ended": "nothing outstanding"}
            return rep
        self._note("observing", why=why, interval_s=self.observe_interval_s,
                   note="read-only polling and reconciliation continue until flat is verified or the owner stops them")
        cycles, ended = 0, None
        try:
            while self.max_observe_cycles is None or cycles < self.max_observe_cycles:
                self.sleep_fn(self.observe_interval_s)
                cycles += 1
                try:
                    self.observe()
                except Exception as exc:
                    self._note("observe_failed", error=type(exc).__name__, cycle=cycles)
                if self._resolved(self.report()):
                    ended = "resolved: broker and ledger agree nothing is open"
                    break
            else:
                ended = f"cycle limit {self.max_observe_cycles} reached (test bound): exposure or uncertainty OUTSTANDING"
        except KeyboardInterrupt:
            ended = "STOPPED BY THE OWNER (Ctrl+C) with exposure or uncertainty OUTSTANDING; run `observe` to resume"
        self.observation = {"cycles": cycles, "ended": ended}
        self._note("observation_ended", why=ended, cycles=cycles)
        return self.report()

    # ---------------------------------------------------------------- the scripted session (plan section 4)
    def run(self) -> dict:
        if self.restart:
            self._note("not_rerun", why="RESTARTED SESSION: the script is never re-run; observe and reconcile only, "
                                        "then the owner decides")
            try:
                self.observe()
            except Exception as exc:
                self._note("observe_failed", error=type(exc).__name__)
            return self.observe_until_resolved("restarted session (observe only)")
        pf = self.preflight()
        blockers = [f"{i['check']}: {'; '.join(i['reasons'])}" for i in pf["items"] if not i["ok"]]
        if blockers:
            self._note("not_started", blockers=blockers)
            return self.report()
        s, pol = self.settings, self.policy
        qty, sym = int(pol.max_shares_per_order), s.symbol
        wait_cancel, wait_fill = float(pol.cancel_confirm_timeout_seconds), float(s.fill_wait_seconds)

        def stop_now():
            return self._kill_on() or next((("UNKNOWN OUTCOME: " + a["order_id"]) for a in self.lab.attention()
                                            if a["what"] == "unknown submission outcome"), None)

        # step 1: a resting buy that should not fill (stop_distance below only sizes the entry check; the real stop is
        # set from the average fill price in step 5)
        q, why = self._quote("1 resting buy")
        if not q:
            return self._halt(f"QUOTE REFUSED before step 1 (nothing sent): {'; '.join(why)}")
        px = round(q.bid * (1 - s.resting_offset_pct / 100), 2)
        r1 = self.lab.request_entry(sym, qty, px, px * s.stop_distance_pct / 100, source=MECHANICS_SOURCE)
        self._pricing = None
        self._note("1 resting buy", order_id=r1["order_id"], submitted=r1["submitted"], reasons=r1.get("reasons"))
        if r1["submitted"] is not True:
            return self._halt(f"step 1 not accepted: {r1.get('reasons')}")
        # step 2: lookup by client order id
        try:
            found = self.adapter.lookup(r1["order_id"])
            self._note("2 lookup", found=bool(found))
        except BrokerUnavailable as exc:
            self._note("2 lookup", error=str(exc))
        if stop_now():
            return self._halt(stop_now())
        # step 3: cancel and confirm
        c = self.lab.cancel(r1["order_id"], "plan step 3")
        if not c["requested"] or not self._wait(lambda: self._state(r1["order_id"]) in (L.CANCELLED, L.FILLED), wait_cancel):
            return self._halt(f"step 3: cancellation not confirmed ({c['status']})")
        if self._state(r1["order_id"]) == L.FILLED or self.lab.state()["positions"]:
            return self._halt("step 3: the resting buy filled; unexpected exposure")
        if stop_now():
            return self._halt(stop_now())
        # step 4: a marketable buy within the bound
        q, why = self._quote("4 marketable buy")
        if not q:
            return self._halt(f"QUOTE REFUSED before step 4 (nothing sent): {'; '.join(why)}")
        px = round(q.ask * (1 + s.limit_price_bound_pct / 100), 2)
        r2 = self.lab.request_entry(sym, qty, px, px * s.stop_distance_pct / 100, source=MECHANICS_SOURCE)
        self._pricing = None
        self._note("4 marketable buy", order_id=r2["order_id"], submitted=r2["submitted"], reasons=r2.get("reasons"))
        if r2["submitted"] is not True:
            return self._halt(f"step 4 not accepted: {r2.get('reasons')}")
        if not self._wait(lambda: self._state(r2["order_id"]) in L.TERMINAL, wait_fill):
            self.lab.cancel(r2["order_id"], "step 4 did not fill in time")
            self._wait(lambda: self._state(r2["order_id"]) in L.TERMINAL, wait_cancel)
        held = self.lab.state()["positions"].get(sym, {}).get("qty", Q.ZERO)
        if not held:
            return self._halt("step 4: nothing filled; nothing held")
        if not Q.is_whole(held) or stop_now():
            return self._halt(stop_now() or "FRACTIONAL POSITION after step 4")
        # step 5: protective stop (stop_after_fill), then cancel it to free the shares for the exit
        if pol.protection_method == "stop_after_fill":
            p = self.lab.protect(r2["order_id"], stop_pct=s.stop_distance_pct)      # below the AVERAGE FILL PRICE
            stop_o = self.lab.state()["orders"].get(f"{r2['order_id']}:stop1")
            self._note("5 protective stop", submitted=p["submitted"], reasons=p.get("reasons"),
                       stop_price=stop_o.ref_price if stop_o else None,
                       avg_fill_price=self.lab.state()["orders"][r2["order_id"]].avg_fill_price)
            if p["submitted"] is not True:
                return self._halt(f"step 5: protective stop not placed: {p.get('reasons')}")
            stop_cid = f"{r2['order_id']}:stop1"
            sc = self.lab.cancel(stop_cid, "free the shares for the planned exit")
            if not sc["requested"] or not self._wait(lambda: self._state(stop_cid) in L.TERMINAL, wait_cancel):
                return self._halt("step 5: stop cancellation not confirmed; no exit sent while the stop may work")
            if self._state(stop_cid) == L.FILLED:
                return self.report_after_observe("the protective stop filled (position closed by the stop)")
        # step 6: exit within the bound, one contingency retry
        for attempt in (1, 2):
            held = self.lab.state()["positions"].get(sym, {}).get("qty", Q.ZERO)
            if not held:
                break
            q, why = self._quote(f"6 exit {attempt}")
            if not q:
                return self._halt(f"QUOTE REFUSED before exit {attempt} (nothing sent): {'; '.join(why)}")
            px = round(q.bid * (1 - s.limit_price_bound_pct / 100), 2)
            ex = self.lab.exit_position(sym, int(held), px, f"plan step 6, attempt {attempt}")
            self._pricing = None
            self._note(f"6 exit {attempt}", order_id=ex["order_id"], submitted=ex["submitted"], reasons=ex.get("reasons"))
            if ex["submitted"] is not True:
                return self._halt(f"exit {attempt} not sent: {ex.get('reasons')}")
            if self._wait(lambda: self._state(ex["order_id"]) == L.FILLED, wait_fill):
                break
            c = self.lab.cancel(ex["order_id"], f"exit {attempt} did not fill in time")
            if not c["requested"] or not self._wait(lambda: self._state(ex["order_id"]) in L.TERMINAL, wait_cancel):
                return self._halt(f"exit {attempt}: cancellation not confirmed; no further exit while it may work")
        return self.report_after_observe("script finished")

    def report_after_observe(self, why: str) -> dict:
        self._note("final", why=why)
        try:
            self.observe()
        except Exception as exc:
            self._note("observe_failed", error=type(exc).__name__)
        return self.observe_until_resolved(why)

    # ---------------------------------------------------------------- the report (derived from the records)
    def report(self) -> dict:
        st, evs = self.lab.state(), self.ledger.events()
        open_orders = [L.order_dict(o) for o in st["orders"].values() if o.state in L.LIVE or o.state == L.HELD]
        recon = [e["kind"] for e in evs if e["kind"] in ("reconciliation_complete", "reconciliation_incomplete",
                                                          "reconciliation_failed")]
        sent = any(o.submit_attempts for o in st["orders"].values())
        attention = self.lab.attention()
        verified_flat = (sent and not st["positions"] and not open_orders and recon
                         and recon[-1] == "reconciliation_complete" and not st["discrepancies"] and not attention
                         and not st["fractional_unsupported"])
        halts = [n["why"] for n in self.notes if n["step"] == "halt"]
        if verified_flat and halts:          # a halted script is never "complete", even when it ended flat
            status = f"HALTED ({halts[0]}): flat, verified by reconciliation; the script did not finish"
        elif verified_flat:
            status = "COMPLETE (mechanics only): broker and ledger agree nothing is open"
        elif not sent and not st["positions"] and not open_orders:
            status = "NOT STARTED: nothing was sent"
        else:
            status = "INCOMPLETE: exposure or uncertainty outstanding; NOT finished, NOT flat, NOT safe"
        return Q.jsonable({
            "status": status, "halted": halts[0] if halts else None, "session_date": self.session_date,
            "positions": {s: {"qty": v["qty"]} for s, v in st["positions"].items()},
            "open_orders": open_orders, "attention": attention, "discrepancies": st["discrepancies"],
            "fractional_unsupported": st["fractional_unsupported"], "last_reconciliation": recon[-1] if recon else None,
            "emergency_stop": self.lab.stop_report(), "steps": self.notes, "observation": self.observation,
            "write_refusals": [e["payload"] for e in evs if e["kind"] in ("broker_reject", "cancel_request_failed")
                               and "REFUSED" in str(e["payload"])],
            "note": REPORT_NOTE})
