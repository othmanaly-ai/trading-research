"""Read-only paper-account rehearsal: one bounded pass of GET requests. It is NOT an order-mechanics test.

What it checks, each with its evidence and one of five results:
  PASS          the check ran and the condition holds
  FAIL          the check ran and the condition does not hold (for example a wrong account or open exposure)
  UNAVAILABLE   the broker or data host could not be asked or did not answer usably (nothing is concluded)
  UNASSESSED (market closed)  quote freshness is judged only in the regular session; the quote is still shown
  NOT RUN       an earlier result made this check meaningless (for example no clock: quote age cannot be measured)

Checks: paper host; intended account identity (owner-confirmed reference), ACTIVE and unblocked; broker clock and its
offset from the local clock; market open or closed; positions and open orders; local-versus-broker reconciliation
(the local side is whatever the supervised-session ledgers record, read-only; with no ledger, the local side is flat);
and quote validity and age against the recorded maximum quote age, judged only while the market is open.

Isolation:
- Every request goes through `GetOnly`, which refuses any method but GET before the transport is reached. The caller
  also builds the transport with a write gate that always refuses, so a write would be refused twice. No order adapter
  write method is called.
- No ledger is created or written; nothing goes to the supervised-session records (`paper_mechanics`), so a rehearsal
  can never look like a paper session, and it never blocks the real session's date.
- Bounded: at most MAX_REQUESTS requests in one pass, no loop, no retry.
- Passing the rehearsal shows that the account can be read and checked. It shows nothing about order handling, and
  nothing about any strategy.
"""

from __future__ import annotations

from datetime import datetime, timezone

from trading.execution_lab import intended_account
from trading.execution_lab import ledger as L
from trading.paper_adapter import controls as C
from trading.paper_adapter import quotes as QT
from trading.paper_adapter.alpaca_orders import (AlpacaPaperOrderAdapter, BrokerUnavailable, LocallyRefused,
                                                 MalformedBrokerData)

PASS, FAIL, UNAVAILABLE, NOT_RUN = "PASS", "FAIL", "UNAVAILABLE", "NOT RUN"
MARKET_CLOSED = "UNASSESSED (market closed)"     # quote freshness is never judged outside the regular session
MAX_REQUESTS = 12
LABEL = ("READ-ONLY PAPER REHEARSAL · GET requests only · no order sent, cancelled or changed · "
         "NOT an order-mechanics test")


class GetOnly:
    """Wraps a transport: GET passes through; every other method is refused locally. One request log and one bound
    cover BOTH hosts: paper-host GETs made here, and data-host attempts made through `data_attempt`. Every attempt is
    logged before it is made, so a failed attempt is counted too, with its outcome."""

    def __init__(self, inner, max_requests: int = MAX_REQUESTS):
        self.inner, self.max_requests, self.calls = inner, max_requests, []
        self.host = getattr(inner, "host", None)

    def _start(self, host: str, path: str) -> dict:
        if len(self.calls) >= self.max_requests:
            raise LocallyRefused(f"REHEARSAL REQUEST BOUND ({self.max_requests}) reached: {path} not requested")
        rec = {"host": host, "method": "GET", "path": path, "outcome": "attempted (no answer recorded)"}
        self.calls.append(rec)
        return rec

    def request(self, method: str, path: str, params: dict | None = None, body: dict | None = None):
        if method != "GET" or body is not None:
            raise LocallyRefused(f"REHEARSAL IS READ-ONLY: {method} {path} refused before the transport")
        rec = self._start("paper", path)
        try:
            status, js = self.inner.request("GET", path, params=params)
        except Exception as exc:
            rec["outcome"] = f"failed: {type(exc).__name__}"
            raise
        rec["outcome"] = f"HTTP {status}"
        return status, js

    def data_attempt(self, fn, path: str):
        """One data-host GET through `fn`. The launcher's read-only client makes exactly one HTTP attempt per call (no
        rate-limit retry), so one call is one request. Counted against the same bound."""
        rec = self._start("data", path)
        try:
            out = fn()
        except Exception as exc:
            rec["outcome"] = f"failed: {type(exc).__name__}"
            raise
        rec["outcome"] = "answered" if out is not None else "answered (no quote record)"
        return out


def _item(check: str, result: str, evidence: str, **kw) -> dict:
    return {"check": check, "result": result, "evidence": evidence, **kw}


def _local_expected(ledgers: list[list[dict]]) -> tuple[dict, list[str], str]:
    """Positions and open client order ids the supervised-session ledgers expect (read-only events), and where from."""
    if not ledgers:
        return {}, [], "no supervised-session ledger exists: the local side expects a flat account"
    pos, live = {}, []
    for events in ledgers:
        st = L.derive(events, 0.0)
        for s, v in st["positions"].items():
            pos[s] = pos.get(s, 0) + v["qty"]
        live += [cid for cid, o in st["orders"].items() if o.state in L.LIVE]
    return {s: q for s, q in pos.items() if q}, live, f"{len(ledgers)} supervised-session ledger(s), read-only"


def rehearse(transport, *, now_fn, intended=None, quote_fn=None, symbol: str = "SPY", max_quote_age_s=None,
             ledgers: list[list[dict]] | None = None) -> dict:
    """One read-only pass. `transport` is wrapped in GetOnly here; `quote_fn()` returns the newest raw quote record
    (data host, read-only client). Returns the report; writes nothing."""
    t = GetOnly(transport)
    ref, ref_ev = intended if intended is not None else intended_account.load()
    items = []
    started = now_fn().astimezone(timezone.utc)

    host = C.host_reasons(t)
    items.append(_item("paper host only", FAIL if host else PASS, "; ".join(host) or str(t.host)))

    acct = C.account_reasons(t, ref)
    unavailable = [r for r in acct if r.startswith("ACCOUNT UNVERIFIABLE")]
    real = [r for r in acct if not r.startswith(("NOT PAPER", "ACCOUNT UNVERIFIABLE"))]
    items.append(_item("intended account: owner-confirmed reference, ACTIVE, unblocked",
                       FAIL if real else UNAVAILABLE if unavailable else PASS,
                       "; ".join(real + unavailable) or f"answered by the confirmed account ({ref_ev})"))

    clock = QT.ClockOffset()
    clock_r = clock.measure(t, now_fn)
    is_open, clk_ev = None, clock.evidence
    if not clock_r:
        try:
            st, js = t.request("GET", "/v2/clock")
            if st == 200 and isinstance(js, dict) and isinstance(js.get("is_open"), bool):
                is_open = js["is_open"]
                clk_ev += f"; is_open={is_open}, next_open={js.get('next_open')}, next_close={js.get('next_close')}"
        except (LocallyRefused, TimeoutError, OSError) as exc:
            clk_ev += f"; market state unavailable ({type(exc).__name__})"
    items.append(_item("broker clock and offset", UNAVAILABLE if clock_r else PASS, "; ".join(clock_r) or clk_ev,
                       offset_s=clock.offset_s))
    items.append(_item("market state read from the broker clock", UNAVAILABLE if is_open is None else PASS,
                       "unknown" if is_open is None else "OPEN: regular session in progress" if is_open
                       else "CLOSED: no regular session in progress", is_open=is_open))

    adapter = AlpacaPaperOrderAdapter(t, guard=lambda: (_ for _ in ()).throw(PermissionError("rehearsal: read-only")))
    try:
        broker_exact = adapter.positions()                 # exact signed quantities; zero positions are omitted
        broker_pos = {s: str(q) for s, q in broker_exact.items()}
        broker_open = adapter.open_orders()
        exposure_ok = True
    except (BrokerUnavailable, LocallyRefused, MalformedBrokerData, TimeoutError) as exc:
        broker_pos, broker_open, exposure_ok = None, None, False
        items.append(_item("positions and open orders", UNAVAILABLE, f"{type(exc).__name__}: {str(exc)[:160]}"))
    if exposure_ok:
        flat = not broker_pos and not broker_open
        items.append(_item("positions and open orders", PASS if flat else FAIL,
                           "flat: no positions, no open orders" if flat else
                           f"{len(broker_pos)} position(s), {len(broker_open)} open order(s)",
                           positions=broker_pos, open_orders=[o["client_order_id"] for o in broker_open]))
        exp_pos, exp_live, src = _local_expected(ledgers or [])
        if ledgers:
            cmp_name = "session-ledger exposure comparison (positions and open orders)"
            scope = ("compares the positions and open orders the supervised-session ledgers expect with the broker's; "
                     "it does not re-verify fills or order histories (the supervised session's reconciliation does)")
        else:
            cmp_name = "flat-account comparison (no executed orders exist to reconcile)"
            scope = ("no order has ever been sent by this system, so there is no executed order to reconcile; this only "
                     "confirms the broker account holds no positions and no open orders, as expected")
        disc = [f"position {s}: local {exp_pos.get(s, 0)}, broker {broker_exact.get(s, 0)}"
                for s in sorted(set(exp_pos) | set(broker_exact)) if exp_pos.get(s, 0) != broker_exact.get(s, 0)]
        bro_ids = {o["client_order_id"] for o in broker_open}
        disc += [f"open order {c}: local LIVE, not open at the broker" for c in exp_live if c not in bro_ids]
        disc += [f"open order {c}: open at the broker, unknown locally" for c in sorted(bro_ids - set(exp_live))]
        items.append(_item(cmp_name, FAIL if disc else PASS,
                           "; ".join(disc) or ("broker account flat, as expected" if not ledgers
                                               else f"positions and open orders agree ({src})"),
                           scope=scope, local_source=src, discrepancies=disc))
    else:
        items.append(_item("flat-account comparison" if not ledgers else "session-ledger exposure comparison",
                           NOT_RUN, "broker exposure unavailable"))

    q_item = "quote validity and freshness"
    if quote_fn is None:
        items.append(_item(q_item, NOT_RUN, "no quote source configured"))
    else:
        try:
            raw = t.data_attempt(quote_fn, f"/v2/stocks/{symbol}/quotes/latest?feed=iex (data host)")
        except Exception as exc:                     # data host unreachable or refused: not a FAIL of the quote
            raw, err = None, f"{type(exc).__name__}: {str(exc)[:160]}"
        else:
            err = None
        if err:
            items.append(_item(q_item, UNAVAILABLE, err))
        else:
            q, parse_r = QT.parse(symbol, raw)
            age_r = QT.check(q, symbol, clock.broker_now(now_fn()), max_quote_age_s) if q else []
            age = None
            if q and clock.broker_now(now_fn()) is not None:
                age = round((clock.broker_now(now_fn()) - q.t).total_seconds(), 3)
            shown = q.as_dict() if q else None
            if parse_r:
                res, ev = FAIL, "; ".join(parse_r)
            elif is_open is None:
                res, ev = NOT_RUN, "market state unknown: freshness not judged"
            elif not is_open:
                res, ev = MARKET_CLOSED, (f"freshness NOT ASSESSED: the market is closed (quote shown for information "
                                          f"only, age {age} s; the {max_quote_age_s} s limit applies in the regular "
                                          "session)")
            else:
                res, ev = (FAIL if age_r else PASS), "; ".join(age_r) or f"valid, {age} s old (maximum {max_quote_age_s} s)"
            items.append(_item(q_item, res, ev, quote=shown, age_s=age))

    results = [i["result"] for i in items]
    overall = (FAIL if FAIL in results else UNAVAILABLE if UNAVAILABLE in results else
               "PASS (market closed: quote freshness UNASSESSED)" if MARKET_CLOSED in results else
               "PASS" if all(r == PASS for r in results) else "INCOMPLETE")
    return {"label": LABEL, "started_utc": started.isoformat(timespec="seconds"),
            "finished_utc": now_fn().astimezone(timezone.utc).isoformat(timespec="seconds"),
            "overall": overall, "items": items,
            "write_capability": {
                "cannot_send_orders": "structural: every non-GET request is refused by GetOnly before the transport, and "
                                      "the launcher's transport write gate always refuses; no submit or cancel call "
                                      "exists here. This holds whatever TRADING_MODE, ORDER_SUBMISSION_ENABLED or an "
                                      "authorization file say.",
                "settings_status_not_relied_on": "orders are ALSO currently blocked by settings (submission disabled, "
                                                 "no authorization); the rehearsal does not depend on that"},
            "requests": {"count": len(t.calls), "bound": t.max_requests, "methods": "GET only",
                         "paper_host": sum(c["host"] == "paper" for c in t.calls),
                         "data_host": sum(c["host"] == "data" for c in t.calls),
                         "failed": sum(c["outcome"].startswith("failed") for c in t.calls), "log": t.calls},
            "not_evidence_of": ["order submission, acknowledgement, fills, protection or cancellation (no order exists)",
                                "Milestone 1 acceptance", "any strategy's performance"]}
