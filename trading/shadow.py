"""SHADOW mode, offline portion (roadmap Milestone 2): completed bars in, "would-have" decisions out. No orders.

Each completed 1-minute bar goes to a strategy through trading.engine's interface (SessionStrategy, Decision,
EntryPlan). Every entry, exit or skip is recorded with its reason in the execution lab's append-only ledger
(trading/execution_lab/ledger.py). Fills are MODELED with trading.costs; sizing and loss limits are trading.risk
(OWNER_BASELINE_2026_11_03 by default). The fill, stop, breach, time-exit and carry rules are trading.engine.execute_plan's,
applied one bar at a time; a test checks that both give the same trades.

- Idempotent: every record has a deterministic event id (bar time, session, would-have order id
  <strategy version>:<session>:<sequence>), and the ledger ignores a repeated id. A duplicate bar is stored only in
  the ledger's duplicates table and changes nothing.
- Restart: the runner re-reads its own inputs (bars and session closes) from the ledger and recomputes state. Missing
  decision records, for example after a crash between storing a bar and deciding, are written once. Existing ones are
  ignored.
- Event timestamps come from the bars, never the wall clock, so replaying the same bars gives byte-identical records.
- A ledger written under another fingerprint (strategy, parameters, limits, costs, equity, symbol) is refused.
- Strategy sources go through the execution lab's registry check: only SYNTHETIC sources pass while
  config/approved_strategies.json is empty.

Boundary: no network, no broker client, no credentials, no order submission (not even to the lab's fake broker).
Labels on every record: SHADOW (OFFLINE), modeled fills, not orders.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import marshal
import math
from dataclasses import asdict

import pandas as pd

from trading import backtest, costs as costs_module, engine, risk as risk_module
from trading.backtest import DayData, _net_if_closed
from trading.costs import BASE, CostModel
from trading.engine import CARRY, MINUTE, UNRESOLVED, Decision, EntryPlan, acceptance_limit, first_bad_minute
from trading.execution_lab.intents import IntentSource, source_refusal
from trading.execution_lab.ledger import Ledger
from trading.risk import OWNER_BASELINE_2026_11_03, RiskLimits, RiskState, size_position
from trading.sessions import Session
from trading.validate import bars_to_frame

SHADOW_VERSION = "shadow-offline-v1"
LABEL = "SHADOW (OFFLINE): would-have decisions with modeled fills; no order was submitted"
INPUT_KINDS = ("bar", "session_close")


class ShadowRefused(Exception):
    pass


def bar_problems(bar) -> list[str]:
    """Why a bar may not change position, equity or risk (empty = valid): the engine's structural checks."""
    if not isinstance(bar, dict):
        return ["bar is not a record"]
    v = {k: bar.get(k) for k in ("o", "h", "l", "c", "v")}
    bad = [k for k, x in v.items() if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x)]
    if bad:
        return [f"non-numeric or non-finite {', '.join(bad)}"]
    out = []
    if min(v["o"], v["h"], v["l"], v["c"]) <= 0:
        out.append("non-positive price")
    if v["h"] < max(v["o"], v["c"], v["l"]) or v["l"] > min(v["o"], v["c"], v["h"]):
        out.append("invalid OHLC (high/low do not bound open and close)")
    if v["v"] < 0:
        out.append("negative volume")
    return out


def code_fingerprint(strategy) -> str:
    """The code that decides: the strategy's own methods (compiled code, so a patched method counts), its instance
    attributes and module, and the modules whose rules the runner applies. Any change gives a new fingerprint."""
    h = hashlib.sha256()
    cls = type(strategy)
    for klass in cls.__mro__[:-1]:
        for name, fn in sorted(vars(klass).items()):
            f = getattr(fn, "__func__", fn)
            if inspect.isfunction(f):
                h.update(f"{klass.__qualname__}.{name}".encode() + marshal.dumps(f.__code__))
            elif not name.startswith("__"):
                h.update(f"{klass.__qualname__}.{name}={fn!r}".encode())
    h.update(repr(sorted(vars(strategy).items())).encode())
    mods = {m.__name__: m for m in (inspect.getmodule(cls), inspect.getmodule(ShadowRunner), engine, risk_module,
                                     costs_module, backtest)}
    for name in sorted(mods):                                   # a fixed order: the same in every process
        h.update(name.encode() + inspect.getsource(mods[name]).encode())
    return h.hexdigest()[:16]


# ---------------------------------------------------------------- the fixed synthetic strategy

SYNTHETIC_SOURCE = IntentSource("lab_synthetic", "shadow-synthetic-drift", "v1",
                                "SYNTHETIC fixed rule for offline shadow tests; not a strategy candidate, no signal")


class SyntheticFirstHalfHourRise:
    """SYNTHETIC. If the first 30 minutes closed above the first bar's open, plan a long entry at O+30 (fallback 2
    minutes) with the stop at the first-30-minute low. It exists to exercise the shadow mechanics. It is not a
    research candidate, and nothing about its returns is evidence."""

    name = "shadow-synthetic-drift"
    minutes = 30
    fallback_minutes = 2

    def params(self) -> dict:
        return {"minutes": self.minutes, "fallback_minutes": self.fallback_minutes}

    def decision_time(self, session: Session) -> pd.Timestamp:
        return pd.Timestamp(session.open_utc) + self.minutes * MINUTE

    def decide(self, day: DayData) -> Decision:
        o, d = pd.Timestamp(day.session.open_utc), self.decision_time(day.session)
        if first_bad_minute(day) < d:
            return Decision(None, "data: check failed before decision")
        b = day.bars[(day.bars.index >= o) & (day.bars.index < d)]
        first_open, last_close = float(b["open"].iloc[0]), float(b["close"].iloc[-1])
        if not last_close > first_open:
            return Decision(None, "synthetic rule: no first-half-hour rise")
        return Decision(EntryPlan(decision_time=d, decision_price=last_close, window_start=d,
                                  window_end=d + self.fallback_minutes * MINUTE, stop=float(b["low"].min()),
                                  median_volume=float(b["volume"].median()),
                                  info={"first_open": first_open, "last_close": last_close}))


# ---------------------------------------------------------------- the runner

class ShadowRunner:
    def __init__(self, ledger: Ledger, sessions: list[Session], strategy, source: IntentSource = SYNTHETIC_SOURCE,
                 limits: RiskLimits = OWNER_BASELINE_2026_11_03, costs: CostModel = BASE,
                 start_equity: float = 100_000.0, symbol: str = "SYN", crash_after_input: bool = False):
        self.ledger, self.sessions, self.strategy, self.source = ledger, sessions, strategy, source
        self.limits, self.costs, self.symbol = limits, costs, symbol
        self.crash_after_input = crash_after_input            # TEST HOOK: stop after storing an input, before deciding
        refusal = source_refusal(source)
        if refusal:
            raise ShadowRefused(refusal)
        self.fp = "shadow-" + hashlib.sha256(json.dumps({
            "version": SHADOW_VERSION, "strategy": strategy.name, "params": strategy.params(),
            "source": asdict(source), "limits": asdict(limits), "costs": asdict(costs),
            "start_equity": start_equity, "symbol": symbol, "code": code_fingerprint(strategy)},
            sort_keys=True).encode()).hexdigest()[:16]
        others = {e["config_version"] for e in ledger.events()} - {self.fp}
        if others:
            raise ShadowRefused(f"ledger was written under another fingerprint {sorted(others)} (this run: {self.fp})")
        self.equity = start_equity
        self.risk = RiskState(limits, peak_equity=start_equity)
        self.session, self.bars, self.phase, self.plan, self.pos, self.carry = None, [], None, None, None, None
        self.last_t, self.seen, self.closed = None, set(), set()
        self.recorded = {e["event_id"] for e in ledger.events()}    # a restart re-derives these; never re-append them
        for e in ledger.events():                              # restart: recompute state from the stored inputs
            if e["kind"] == "bar":
                self._bar(e["payload"]["bar"])
            elif e["kind"] == "session_close":
                self._close(e["payload"]["session"])

    # ---------------------------------------------------------------- inputs
    def on_bar(self, bar: dict) -> str:
        """Feed one COMPLETED bar (Alpaca shape: t, o, h, l, c, v). Returns processed / duplicate / late / outside."""
        try:
            t = pd.Timestamp(bar["t"])
            if t.tzinfo is None or pd.isna(t):
                raise ValueError("no time zone")
        except (KeyError, TypeError, ValueError):
            raw = json.dumps(bar, sort_keys=True, default=str)
            self.ledger.append(f"rejected:unreadable:{hashlib.sha256(raw.encode()).hexdigest()[:16]}", "unknown",
                               "bar_rejected", "shadow", {"bar": raw[:500], "reason": "unreadable bar time",
                                                          "label": LABEL}, None, self.fp)
            return "rejected"
        eid = f"bar:{self.symbol}:{t.isoformat()}"
        s = self._session_of(t)
        if eid in self.seen:
            self.ledger.append(eid, (t + MINUTE).isoformat(), "bar", "feed", {"bar": bar}, None, self.fp)
            return "duplicate"                                 # the ledger keeps the repeat in its duplicates table
        if s is None or str(s.date) in self.closed or (self.last_t is not None and t <= self.last_t):
            why = "outside a regular session" if s is None else "late (after a newer bar or the session close)"
            self._rec(f"rejected:{eid}", t + MINUTE, "bar_rejected", {"bar": bar, "reason": why})
            return "outside" if s is None else "late"
        self.ledger.append(eid, (t + MINUTE).isoformat(), "bar", "feed", {"bar": bar}, None, self.fp)
        if self.crash_after_input:
            raise SystemExit("TEST HOOK: crashed after storing the bar")
        self._bar(bar)
        return "processed"

    def close_session(self, session_date: str) -> None:
        """The feed's end of a session: decisions that were waiting for bars that never came are made now."""
        if session_date in self.closed:
            return
        s = next(x for x in self.sessions if str(x.date) == session_date)
        self.ledger.append(f"session_close:{session_date}", pd.Timestamp(s.close_utc).isoformat(), "session_close",
                           "feed", {"session": session_date}, None, self.fp)
        self._close(session_date)

    # ---------------------------------------------------------------- records
    def _rec(self, eid: str, ts: pd.Timestamp, kind: str, payload: dict, order_id: str | None = None) -> None:
        if eid in self.recorded:
            return
        self.recorded.add(eid)
        self.ledger.append(eid, pd.Timestamp(ts).isoformat(), kind, "shadow", {**payload, "label": LABEL}, order_id,
                           self.fp)

    def decisions(self) -> list[dict]:
        return [e for e in self.ledger.events() if e["kind"] not in INPUT_KINDS]

    def decision_log(self) -> bytes:
        """The decision records as bytes (no ledger sequence numbers), for byte-for-byte replay comparison."""
        return json.dumps([[e["event_id"], e["ts_utc"], e["kind"], e["order_id"], e["payload_json"],
                            e["config_version"]] for e in self.decisions()], separators=(",", ":")).encode()

    def state(self) -> dict:
        r = self.risk
        return {"equity": self.equity, "phase": self.phase, "session": str(self.session.date) if self.session else None,
                "position": dict(self.pos) if self.pos else None, "carry": dict(self.carry) if self.carry else None,
                "risk": {"peak_equity": r.peak_equity, "halted": r.halted, "blocked_day": str(r.blocked_day),
                         "day_start_equity": {str(k): v for k, v in r.day_start_equity.items()},
                         "max_drawdown_seen": r.max_drawdown_seen, "halt_event": r.halt_event},
                "last_bar": self.last_t.isoformat() if self.last_t is not None else None}

    # ---------------------------------------------------------------- the decision rules (execute_plan, bar by bar)
    def _session_of(self, t: pd.Timestamp) -> Session | None:
        return next((s for s in self.sessions if pd.Timestamp(s.open_utc) <= t < pd.Timestamp(s.close_utc)), None)

    def _cid(self, kind: str = "0001") -> str:
        return f"{self.strategy.name}-{self.source.version}:{self.session.date}:{kind}"

    def _bar(self, bar: dict) -> None:
        t = pd.Timestamp(bar["t"])
        s = self._session_of(t)
        self.seen.add(f"bar:{self.symbol}:{t.isoformat()}")
        problems = bar_problems(bar)
        if problems:                                            # recorded; position, equity and risk stay as they were
            self.last_t = t
            self._rec(f"data_failure:{t.isoformat()}", t + MINUTE, "data_failure", {
                "session": str(s.date), "bar_time": t.isoformat(), "problems": problems, "phase": self.phase,
                "kept": {"equity": self.equity, "position": dict(self.pos) if self.pos else None},
                "effect": "bar ignored for entry, stop, risk and exit; the strategy sees the minute as missing"})
            return
        if self.session is None or s.date != self.session.date:
            self._begin(s, bar)
        self.bars.append(bar)
        self.last_t = t
        if self.phase == "waiting" and t + MINUTE >= self.strategy.decision_time(s):
            self._decide()
        if self.phase == "planned":
            if self.plan.window_start <= t <= self.plan.window_end:
                self._enter(bar)
            elif t > self.plan.window_end:
                self._no_entry(t + MINUTE)
        if self.phase == "open":
            self._manage(bar)

    def _begin(self, s: Session, first_bar: dict) -> None:
        if self.session is not None and str(self.session.date) not in self.closed:
            self._finish()
        self.session, self.bars, self.plan = s, [], None
        t0 = pd.Timestamp(first_bar["t"])
        if self.carry:                                          # engine._carry: exit at the next session's first open
            c, price = self.carry, float(first_bar["o"])
            net = _net_if_closed(self.costs, 1, c["shares"], c["entry_price"], price)
            self.risk.start_day(s.date, self.equity + _net_if_closed(self.costs, 1, c["shares"], c["entry_price"],
                                                                     c["mark"]))
            self.equity += net
            self.risk.observe(s.date, self.equity)
            self._rec(f"exit:{c['order_id']}", t0, "exit", {
                "session": c["session"], "order_id": c["order_id"], "exit_time": t0.isoformat(), "exit_price": price,
                "exit_fill": self.costs.fill_price(price, -1), "reason": f"{c['reason']} ({CARRY})",
                "flags": [UNRESOLVED, CARRY], "shares": c["shares"], "net_pnl": net, "equity_after": self.equity},
                c["order_id"])
            self.carry, self.pos = None, None
        block = self.risk.block_reason(self.equity, s.date)
        self.phase = "waiting"
        if block:
            self._skip(block, t0)

    def _skip(self, reason: str, ts: pd.Timestamp, extra: dict | None = None) -> None:
        self._rec(f"skip:{self.session.date}", ts, "skip", {"session": str(self.session.date), "reason": reason,
                                                            **(extra or {})})
        self.phase = "done"

    def _decide(self) -> None:
        d = self.strategy.decision_time(self.session)
        known = [b for b in self.bars if pd.Timestamp(b["t"]) < d]     # only bars completed by the decision time
        dec = (self.strategy.decide(DayData(self.session, bars_to_frame(known), None)) if known
               else Decision(None, "data: check failed before decision"))
        if dec.plan is None:
            self._skip(dec.reason, d, {"info": dec.info})
        else:
            self.plan, self.phase = dec.plan, "planned"

    def _no_entry(self, ts: pd.Timestamp) -> None:
        p = self.plan
        expired = p.window_end < p.window_start + 2 * MINUTE
        self._skip("entry expired (no bar by C-60)" if expired else "data: no entry price", ts)

    def _enter(self, bar: dict) -> None:
        p, t = self.plan, pd.Timestamp(bar["t"])
        refusal = source_refusal(self.source)                   # approval re-checked at each entry decision
        if refusal:
            return self._skip(refusal, t)
        price = float(bar["o"])
        if price <= p.stop:
            return self._skip("invalid stop at entry", t)
        rt = p.decision_price * (2 * self.costs.per_side_bp + self.costs.sell_fee_bp) / 1e4
        shares, cap = size_position(self.limits, self.equity, p.decision_price, p.decision_price - p.stop,
                                    p.median_volume, rt, gross_in_use=0.0, positions_in_use=0)
        if shares < 1:
            return self._skip(f"risk: size below 1 share ({cap} cap)", t)
        if price > acceptance_limit(self.limits, self.costs, self.equity, shares, p.stop):
            return self._skip("risk: gap beyond executable limit", t)
        cid = self._cid()
        self.pos = {"session": str(self.session.date), "order_id": cid, "shares": shares, "entry_price": price,
                    "stop": p.stop, "pending_exit": None}
        self.phase = "open"
        self._rec(f"entry:{cid}", t, "entry", {
            "session": str(self.session.date), "order_id": cid, "would_have": True, "side": "buy",
            "entry_time": t.isoformat(), "entry_price": price, "entry_fill": self.costs.fill_price(price, 1),
            "shares": shares, "binding_cap": cap, "stop": p.stop, "decision_time": p.decision_time.isoformat(),
            "decision_price": p.decision_price, "reason": "strategy plan; sized by trading.risk", "info": p.info}, cid)

    def _manage(self, bar: dict) -> None:
        p, t, c = self.pos, pd.Timestamp(bar["t"]), pd.Timestamp(self.session.close_utc)
        if p["pending_exit"]:                                   # a breach exits at the next bar's open
            return self._exit(t, float(bar["o"]), p["pending_exit"], [])
        if t <= c - 2 * MINUTE:
            if float(bar["l"]) <= p["stop"]:
                return self._exit(t + MINUTE, min(float(bar["o"]), p["stop"]), "stop", [])
            breach = self.risk.observe(self.session.date, self.equity + _net_if_closed(
                self.costs, 1, p["shares"], p["entry_price"], float(bar["c"])))
            if breach:
                p["pending_exit"] = breach
        elif t == c - MINUTE:
            self._exit(t, float(bar["o"]), "time exit", [])

    def _exit(self, t: pd.Timestamp, price: float, reason: str, flags: list) -> None:
        p = self.pos
        net = _net_if_closed(self.costs, 1, p["shares"], p["entry_price"], price)
        self.equity += net
        self.risk.observe(self.session.date, self.equity)       # realized result, as run_strategy does
        self._rec(f"exit:{p['order_id']}", t, "exit", {
            "session": p["session"], "order_id": p["order_id"], "exit_time": t.isoformat(), "exit_price": price,
            "exit_fill": self.costs.fill_price(price, -1), "reason": reason, "flags": flags, "shares": p["shares"],
            "net_pnl": net, "equity_after": self.equity,
            "risk": {"peak_equity": self.risk.peak_equity, "halted": self.risk.halted}}, p["order_id"])
        self.pos, self.phase = None, "done"

    def _finish(self) -> None:
        """End of the session's bars: decide what the missing bars leave undecided (engine rules)."""
        end = pd.Timestamp(self.session.close_utc)
        if self.phase == "waiting":
            self._decide()
        if self.phase == "planned":
            self._no_entry(end)
        if self.phase == "open":                                # no exit bar left: carry to the next session's open
            last = self.bars[-1]
            reason = self.pos["pending_exit"] or "time exit"
            self.carry = {**self.pos, "reason": reason, "mark": float(last["c"])}
            self.phase = "carried"

    def _close(self, session_date: str) -> None:
        if self.session is not None and str(self.session.date) == session_date:
            self._finish()
        self.closed.add(session_date)
