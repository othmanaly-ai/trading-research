"""The recorded path of each order, from its ledger events only. Pure and read-only.

intent -> checks -> submission -> acknowledgement -> fills -> protection -> reconciliation

Every stage status comes from a recorded event (its seq, time and payload); a stage with no event is NOT REACHED, never
assumed. Quantities and exposure come from `ledger.derive()`, the single derivation. The same function serves the
offline simulation and, later, a supervised paper session's ledger: the caller labels which one it is.
"""

from __future__ import annotations

from trading.execution_lab import ledger as L
from trading.execution_lab import quantity as Q

STAGES = ("intent", "checks", "submission", "acknowledgement", "fills", "protection", "reconciliation")
DONE, BLOCKED, UNCERTAIN, NOT_REACHED, NOT_APPLICABLE = "DONE", "BLOCKED", "UNCERTAIN", "NOT REACHED", "NOT APPLICABLE"
UNPROTECTED = "UNPROTECTED"     # filled shares without an active protective stop (exposure, not an error by itself)
RECON_KINDS = ("reconciliation_complete", "reconciliation_incomplete")


def _stage(status: str, events: list[dict], detail: str) -> dict:
    return {"status": status, "at_utc": events[-1]["ts_utc"] if events else None,
            "events": [e["seq"] for e in events], "detail": detail}


def _q(v) -> str:
    return Q.text(v) if v is not None else "?"


def build(events: list[dict], start_cash: float, marks: dict | None = None) -> dict:
    st = L.derive(events, start_cash, marks)
    orders = st["orders"]
    by_order: dict[str, list[dict]] = {}
    for e in events:
        if e.get("order_id"):
            by_order.setdefault(e["order_id"], []).append(e)
    recon = [e for e in events if e["kind"] in RECON_KINDS]
    protect_children: dict[str, list[str]] = {}
    for oid, o in orders.items():
        parent = next((e["payload"].get("parent") for e in by_order.get(oid, []) if e["kind"] == "intent_created"), None)
        if o.purpose == "protect" and parent:
            protect_children.setdefault(parent, []).append(oid)
    paths = []
    for oid, o in orders.items():
        ev = by_order.get(oid, [])
        k = lambda *kinds: [e for e in ev if e["kind"] in kinds]          # noqa: E731
        intent = k("intent_created")
        p = intent[0]["payload"] if intent else {}
        src = p.get("source") or {}
        stages = {"intent": _stage(DONE if intent else NOT_REACHED, intent,
                                   f"{o.side} {_q(o.qty)} {o.symbol} ({o.purpose}); "
                                   f"source {src.get('kind', 'broker' if o.purpose == 'protect' else '?')}"
                                   + (f"; stop {p['spec'].get('stop_price')}" if (p.get('spec') or {}).get('stop_price') else ""))}
        blocked, valid = k("blocked", "intent_expired_unsent"), k("validated")
        stages["checks"] = (_stage(BLOCKED, blocked, "; ".join((blocked[-1]["payload"].get("reasons") or [])[:4])
                                   or blocked[-1]["kind"]) if blocked
                            else _stage(DONE, valid, "risk and permission checks passed") if valid
                            else _stage(NOT_REACHED, [], "no check recorded"))
        sub, unk = k("submit_requested"), k("submit_outcome_unknown")
        stages["submission"] = (_stage(UNCERTAIN, unk, "outcome UNKNOWN: reconciliation required; never resubmitted")
                                if unk and o.state == L.UNKNOWN
                                else _stage(DONE, sub, f"{len(sub)} submission(s) recorded") if sub
                                else _stage(NOT_APPLICABLE if blocked else NOT_REACHED, [], "nothing sent"))
        ack, rej = k("broker_ack", "leg_active"), k("broker_reject")
        stages["acknowledgement"] = (_stage(BLOCKED, rej, "rejected by the broker") if rej
                                     else _stage(DONE, ack, f"broker order {o.broker_order_id or '?'}") if ack
                                     else _stage(NOT_APPLICABLE if not sub else
                                                 UNCERTAIN if o.state == L.UNKNOWN else NOT_REACHED, [], "no acknowledgement"))
        fills = k("fill")
        can_fill = o.remaining_qty > 0                    # zero once the order is terminal (filled, cancelled, ...)
        stages["fills"] = _stage(UNCERTAIN if can_fill and (fills or o.state == L.UNKNOWN) else DONE if fills else
                                 NOT_APPLICABLE if (not sub or o.state in L.TERMINAL) else NOT_REACHED, fills,
                                 f"filled {_q(o.filled_qty)} of {_q(o.qty)}"
                                 + (f" @ avg {o.avg_fill_price}" if o.avg_fill_price else "")
                                 + (f"; {_q(o.remaining_qty)} can still fill" if o.remaining_qty > 0 else ""))
        if o.purpose == "entry":
            kids = protect_children.get(oid, [])
            alerts = [e for e in events if e["kind"] == "protection_alert" and e["payload"].get("entry") == oid]
            active = [c for c in kids if orders[c].state in (L.ACCEPTED, L.PARTIALLY_FILLED, L.FILLED)]
            kid_ev = [e for c in kids for e in by_order.get(c, [])]
            if not o.filled_qty:
                stages["protection"] = _stage(NOT_APPLICABLE, [], "nothing filled: nothing to protect")
            elif active:
                stages["protection"] = _stage(DONE, kid_ev, "stop " + ", ".join(f"{c} {orders[c].state}" for c in active))
            else:
                stages["protection"] = _stage(UNPROTECTED, kid_ev + alerts, "; ".join(
                    [f"{c} {orders[c].state}" for c in kids] + [r for a in alerts for r in a["payload"].get("reasons", [])][:4])
                    or "filled shares with no protective stop recorded")
        else:
            stages["protection"] = _stage(NOT_APPLICABLE, [], f"{o.purpose} order")
        # A full reconciliation compares ledger and broker for everything; the latest one after this order's last
        # event is the one that covers its current state.
        own = k("reconciliation")
        after = [e for e in recon if ev and e["seq"] > ev[-1]["seq"]] or [e for e in recon if ev and e["seq"] > ev[0]["seq"]]
        last = after[-1] if after else None
        if last and last["kind"] == "reconciliation_complete":
            stages["reconciliation"] = _stage(DONE, own + [last], "complete: ledger and broker agree")
        elif last:
            disc = last["payload"].get("discrepancies") or []
            stages["reconciliation"] = _stage(UNCERTAIN, own + [last], f"incomplete: {len(disc)} discrepancy(ies): "
                                              + "; ".join(str(d.get("kind")) + " " + str(d.get("order_id") or d.get("symbol") or "")
                                                          for d in disc[:3]))
        elif own:
            stages["reconciliation"] = _stage(UNCERTAIN, own, "this order looked up at the broker; no full reconciliation after it")
        else:
            stages["reconciliation"] = _stage(NOT_REACHED, [], "no reconciliation recorded after this order")
        paths.append({"order_id": oid, "purpose": o.purpose, "symbol": o.symbol, "side": o.side, "qty": o.qty,
                      "state": o.state, "state_label": L.LABEL.get(o.state, o.state),
                      "uncertain": o.state in (L.UNKNOWN, L.CANCEL_PENDING),
                      "remaining_qty": o.remaining_qty, "filled_qty": o.filled_qty, "avg_fill_price": o.avg_fill_price,
                      "reasons": o.reasons, "stages": stages,
                      "first_utc": ev[0]["ts_utc"] if ev else None, "last_utc": ev[-1]["ts_utc"] if ev else None})
    open_orders = [x["order_id"] for x in paths if x["state"] in L.LIVE]
    return {"stages": list(STAGES), "orders": paths,
            "exposure": {"positions": {s: v["qty"] for s, v in st["positions"].items()},
                         "open_orders": open_orders,
                         "uncertain_orders": [x["order_id"] for x in paths if x["uncertain"]],
                         "unprotected": [p for p in st["protection"] if p["unprotected_qty"] > 0],
                         "flat": not st["positions"] and not open_orders},
            "last_reconciliation": ({"kind": recon[-1]["kind"], "at_utc": recon[-1]["ts_utc"], "seq": recon[-1]["seq"]}
                                    if recon else None),
            "flags": st["flags"], "events": len(events)}
