"""Fill Quality Journal (trading/dashboard/fill_journal.py). SYNTHETIC events and quotes only; expected values are
worked by hand in the comments. They are never evidence about execution quality."""

from pathlib import Path

import pytest

from trading.dashboard import fill_journal as F
from trading.dashboard import paper_readiness as PR
from trading.execution_lab import ledger as L


def at(hms):
    return f"2030-06-03T{hms}+00:00"


def session(steps, path=None):
    """steps: (hms, kind, order_id, payload[, event_id]). Returns (events, duplicates) from a real ledger."""
    led = L.Ledger(path)
    for i, (hms, kind, oid, p, *eid) in enumerate(steps):
        led.append(eid[0] if eid else f"{kind}:{oid}:{i}", at(hms), kind, "test", p, oid, "test")
    out = led.events(), led.duplicates()
    led.close()
    return out


def intent(hms, oid, side="buy", qty=100, purpose="entry", parent=None, symbol="SYN"):
    p = {"symbol": symbol, "side": side, "qty": qty, "ref_price": 100.0, "purpose": purpose,
         "spec": {"type": "limit", "limit_price": 100.0}} | ({"parent": parent} if parent else {})
    return [(hms, "intent_created", oid, p), (hms, "validated", oid, {}), (hms, "submit_requested", oid, {})]


def fill(hms, oid, x, qty, price):
    return (hms, "fill", oid, {"exec_id": x, "qty": qty, "price": price}, f"fill:{x}")


def order(j, oid):
    return next(o for o in j["orders"] if o["order_id"] == oid)


Q0 = [{"symbol": "SYN", "t": at("14:30:00"), "bid": 100.00, "ask": 100.04}]       # mid 100.02


def test_partial_then_final_fill_and_buy_cost_by_hand():
    # 40 @ 100.05 + 60 @ 100.08 -> avg 100.068; buy cost = 100.068 - 100.02 = +0.048 / share = 4.799 bp; x100 = 4.80
    ev, dup = session(intent("14:30:02", "E") + [("14:30:03", "broker_ack", "E", {}),
                                                 fill("14:30:04", "E", "F1", 40, 100.05), fill("14:30:06", "E", "F2", 60, 100.08)])
    o = order(F.journal(ev, dup, Q0), "E")
    q = o["quality"]
    assert q["status"] == "MEASURED" and q["avg_fill_price"] == pytest.approx(100.068)
    assert q["diff_per_share"] == pytest.approx(0.048) and q["diff_bp"] == pytest.approx(4.799, abs=1e-3)
    assert q["diff_total"] == pytest.approx(4.8) and q["quote_age_s"] == 2.0
    labels = [r["event"] for r in o["timeline"]]
    assert "partial fill 40 @ 100.05" in labels and "final fill 60 @ 100.08" in labels
    ack = next(r for r in o["timeline"] if r["event"] == "acknowledged")
    assert ack["elapsed_s"] == 1.0                                      # submit 14:30:02 -> ack 14:30:03


def test_sell_sign_positive_means_cost():
    # sell filled 100.21 against mid 100.24: cost = mid - fill = +0.03; selling ABOVE mid is negative (an improvement)
    q1 = [{"symbol": "SYN", "t": at("14:30:00"), "bid": 100.22, "ask": 100.26}]
    for price, expect in ((100.21, 0.03), (100.27, -0.03)):
        ev, dup = session(intent("14:30:01", "X", side="sell", purpose="exit") + [fill("14:30:02", "X", "F", 100, price)])
        assert order(F.journal(ev, dup, q1), "X")["quality"]["diff_per_share"] == pytest.approx(expect)


def test_duplicate_delivery_is_shown_and_never_applied():
    # same event id twice -> ledger duplicates table; same exec id under a new event id -> ignored by derive
    ev, dup = session(intent("14:30:02", "E") + [fill("14:30:04", "E", "F1", 100, 100.05),
                                                 fill("14:30:05", "E", "F1", 100, 100.05),
                                                 ("14:30:06", "fill", "E", {"exec_id": "F1", "qty": 100, "price": 100.05}, "recon:F1")])
    assert len(dup) == 1
    j = F.journal(ev, dup, Q0)
    o = order(j, "E")
    assert o["quality"]["filled_qty"] == "100" and o["state"] == L.FILLED
    flagged = [r for r in o["timeline"] if r["flag"] == "duplicate"]
    assert len(flagged) == 2 and j["duplicates"] == 1
    assert j["summary"]["fill_rate_qty"]["value"] == 1.0


def test_missing_quote_or_timestamp_is_unmeasured_not_zero():
    steps = intent("14:30:02", "E") + [fill("14:30:04", "E", "F1", 100, 100.05)]
    ev, dup = session(steps)
    after = [{"symbol": "SYN", "t": at("14:30:03"), "bid": 100.0, "ask": 100.04}]            # only after submission
    no_t = [{"symbol": "SYN", "bid": 100.0, "ask": 100.04}]                                   # quote without timestamp
    crossed = [{"symbol": "SYN", "t": at("14:30:00"), "bid": 100.05, "ask": 100.00}]
    for quotes, why in ((None, "no quote record on disk"), (after, "at or before submission"),
                        (no_t, "at or before submission"), (crossed, "at or before submission")):
        q = order(F.journal(ev, dup, quotes), "E")["quality"]
        assert q["status"] == "UNMEASURED" and q["diff_per_share"] is None and why in q["reason"]
    s = F.journal(ev, dup, None)["summary"]["worst_price_difference"]
    assert s["value"] is None and s["n"] == 0 and s["of"] == 1


def test_late_protective_stop_is_highlighted_and_summarised():
    # first fill 14:30:04, stop acknowledged 14:30:19 -> 15 s without confirmed protection
    ev, dup = session(intent("14:30:02", "E") + [fill("14:30:04", "E", "F1", 100, 100.05)]
                      + intent("14:30:05", "S", side="sell", purpose="protect", parent="E")
                      + [("14:30:19", "broker_ack", "S", {})])
    j = F.journal(ev, dup, Q0)
    gap = order(j, "E")["unprotected_after_fill"]
    assert gap["seconds"] == 15.0 and gap["open"] is False
    assert any(r.get("unprotected") and r["flag"] == "protection" for r in order(j, "E")["timeline"])
    lu = j["summary"]["longest_unprotected"]
    assert lu["value"] == 15.0 and lu["n"] == 1
    assert order(j, "S")["quality"]["reason"] == "no fill recorded"


def test_never_protected_is_open_until_the_last_event():
    ev, dup = session(intent("14:30:02", "E") + [fill("14:30:04", "E", "F1", 100, 100.05), ("14:31:04", "mark", None, {"symbol": "SYN", "price": 100})])
    j = F.journal(ev, dup, Q0)
    assert order(j, "E")["unprotected_after_fill"] == {"from_utc": at("14:30:04"), "to_utc": at("14:31:04"),
                                                       "seconds": 60.0, "open": True}
    assert j["summary"]["longest_unprotected"]["interval"]["open"] is True


def test_cancelled_and_rejected_orders_count_with_sample_sizes():
    ev, dup = session(intent("14:30:00", "A") + [("14:30:01", "broker_ack", "A", {}), fill("14:30:02", "A", "F1", 20, 100.0),
                                                 ("14:30:03", "cancel_requested", "A", {}), ("14:30:04", "broker_cancelled", "A", {})]
                      + intent("14:31:00", "B") + [("14:31:01", "broker_reject", "B", {"reason": "synthetic"})])
    s = F.journal(ev, dup, Q0)["summary"]
    assert s["cancelled"] == {"value": 1, "n": 2, "basis": "submitted orders"}
    assert s["rejected"]["value"] == 1 and s["orders_filled"] == {"value": 0, "n": 2, "basis": s["orders_filled"]["basis"]}
    assert s["fill_rate_qty"]["value"] == pytest.approx(0.1) and s["fill_rate_qty"]["n"] == 2   # 20 of 200 shares
    tl = [r["event"] for r in order(F.journal(ev, dup, Q0), "A")["timeline"]]
    assert tl[-2:] == ["cancel requested", "cancelled"]


def test_synthetic_session_is_labelled_and_covers_each_case():
    j = F.synthetic()
    assert j["label"].startswith("SYNTHETIC") and "never a paper or live order" in j["label"]
    states = {o["order_id"]: o["state"] for o in j["orders"]}
    assert states["E2"] == L.REJECTED and states["E4"] == L.CANCELLED and j["duplicates"] == 1
    assert order(j, "E1")["unprotected_after_fill"]["seconds"] == 15.0
    assert order(j, "E3")["quality"]["status"] == "UNMEASURED"
    assert j["summary"]["worst_price_difference"]["order_id"] == "E1"


def test_paper_sessions_get_a_journal_marked_unmeasured_without_quotes(tmp_path):
    ev, _ = session(intent("14:30:02", "E") + [fill("14:30:04", "E", "F1", 100, 100.05)], str(tmp_path / "2030-06-03.sqlite"))
    d = PR.collect("s01", paper_records=tmp_path)
    j = d["paper"]["sessions"][0]["fill_journal"]
    assert j["quotes"] is None and order(j, "E")["quality"]["reason"] == F.PAPER_QUOTES_MISSING
    assert d["fill_journal_synthetic"]["label"] == F.SYNTHETIC_LABEL


def test_module_is_read_only_and_never_touches_brokers():
    src = Path(F.__file__).read_text(encoding="utf-8")
    for bad in ("alpaca", "paper_adapter", "trading.operations", "requests", "urllib", "socket", "APCA_",
                "os.environ", "submit_order", "write_text", "write_bytes", "fake_broker", "execution_lab import lab", "order_path"):
        assert bad not in src, bad
