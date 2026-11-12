"""Exact broker-reported quantities (regression for the int() truncation defect found 2026-11-12), OFFLINE.

Fixtures are synthetic responses in Alpaca's documented shapes (numeric fields are strings) through a scripted
FixtureTransport. External networking is blocked. Whether Alpaca paper ever reports a FRACTIONAL execution of a
whole-share order is UNDOCUMENTED; these tests only prove that, if it did, nothing would be truncated, dropped or shown
as flat, and that the system would block entries and escalate."""

import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from trading.costs import BASE
from trading.execution_lab import ledger as L
from trading.execution_lab import quantity as Q
from trading.execution_lab.lab import Clock, Lab, LabConfig
from trading.execution_lab.policy import LAB_TEST_POLICY
from trading.paper_adapter.alpaca_orders import AlpacaPaperOrderAdapter, FixtureTransport, build_order_request

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2030, 6, 3, 14, 5, tzinfo=timezone.utc)
CID = "lab-synthetic-v1:2030-06-03:0001"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("test attempted a network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def writes_enabled(monkeypatch):
    """Isolated to this test process, with the fixture transport only: lets the real guard pass."""
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("ORDER_SUBMISSION_ENABLED", "true")


def order(oid, status, qty="1", filled="0", cid=CID):
    return {"id": oid, "client_order_id": cid, "status": status, "symbol": "SYN", "side": "buy", "qty": qty,
            "filled_qty": filled, "filled_avg_price": None, "type": "limit", "time_in_force": "day",
            "order_class": "simple", "legs": None, "limit_price": "100.00"}


def act(aid, qty, price="100.03", oid="B-1", cum=None):
    return {"id": aid, "order_id": oid, "qty": qty, "price": price, "cum_qty": cum or qty, "side": "buy",
            "symbol": "SYN", "transaction_time": "2030-06-03T14:05:03Z"}


def lab_with(script, ledger=None):
    t = FixtureTransport(script)
    a = AlpacaPaperOrderAdapter(t)
    lab = Lab(ledger or L.Ledger(), a, Clock(T0), LabConfig(), policy=LAB_TEST_POLICY)
    lab.mark("SYN", 100.0)
    return lab, a, t


def posts(t):
    return [r for r in t.requests if r["method"] == "POST"]


# ---------------------------------------------------------------- parsing rules

def test_quantity_parser_is_exact_and_explicit():
    assert Q.qty("0.4") == Decimal("0.4") and Q.qty("12") == 12 and Q.qty(3) == 3 and Q.qty(0.4) == Decimal("0.4")
    assert Q.qty("-2", allow_negative=True) == -2
    for bad in (None, True, "", " ", "abc", "1,5", "1e3", "NaN", "inf", float("nan"), float("inf"), [1], "0x10"):
        with pytest.raises(Q.InvalidQuantity):
            Q.qty(bad)
    with pytest.raises(Q.InvalidQuantity):
        Q.qty("-0.4")                                         # negative only where allowed (positions)
    assert Q.text(Decimal("0.40")) == "0.4" and Q.text(Decimal("2.000")) == "2"


def test_orders_we_send_are_whole_shares_only_and_that_rule_is_separate():
    assert Q.whole_shares(1) == 1 and Q.whole_shares(Decimal("2")) == 2
    for bad in (Decimal("0.4"), 0, -1, True, "1.5"):
        with pytest.raises(Q.InvalidQuantity):
            Q.whole_shares(bad)
    with pytest.raises(Q.InvalidQuantity):
        build_order_request(CID, "SYN", "buy", Decimal("0.4"), {"type": "limit", "time_in_force": "day"})
    lab, a, t = lab_with([])
    for q in (Decimal("0.5"), 1.0, 0, True):
        r = lab.request_entry("SYN", q, 100.0, 0.5)
        assert r["submitted"] is False and any(x.startswith("ENTRY QUANTITY") for x in r["reasons"]), q
    assert posts(t) == []


# ---------------------------------------------------------------- a 0.4-share fill and its remaining quantity

def test_a_0_4_share_fill_is_kept_exactly_never_flat_and_blocks_entries(writes_enabled):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", filled="0.4")),
    ])
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r["submitted"] is True and posts(t)[0]["body"]["qty"] == "1"
    assert lab.poll()["stored"] == 1
    st = lab.state()
    o = st["orders"][r["order_id"]]
    assert o.state == L.PARTIALLY_FILLED and o.filled_qty == Decimal("0.4") and o.remaining_qty == Decimal("0.6")
    assert st["positions"]["SYN"]["qty"] == Decimal("0.4")                      # NOT flat (old code: int -> 0)
    assert st["flags"]["fractional_unsupported"] is True
    raw = [e for e in lab.ledger.db.execute("SELECT payload_json FROM events WHERE kind='fill'")][0][0]
    assert json.loads(raw)["qty"] == "0.4"                                        # stored as exact text
    blocked = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert blocked["submitted"] is False
    assert any(x.startswith("UNSUPPORTED FRACTIONAL QUANTITY") for x in blocked["reasons"])
    assert any("UNSUPPORTED FRACTIONAL" in x["what"] for x in lab.attention())  # escalated, not hidden
    assert len(posts(t)) == 1


def test_fractional_protection_and_exit_are_refused_and_left_unresolved(writes_enabled):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "canceled", filled="0.4")),
    ])
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    lab.poll()                                                                    # 0.4 filled, rest cancelled
    o = lab.state()["orders"][r["order_id"]]
    assert o.state == L.CANCELLED and o.filled_qty == Decimal("0.4") and o.cancelled_qty == Decimal("0.6")
    pr = lab.protect(r["order_id"])
    assert pr["submitted"] is False and pr["reasons"][0].startswith("UNSUPPORTED FRACTIONAL QUANTITY")
    for q in (1, Decimal("0.4")):
        ex = lab.exit_position("SYN", q, 100.0, "flatten")
        assert ex["submitted"] is False
    assert len(posts(t)) == 1 and lab.state()["positions"]["SYN"]["qty"] == Decimal("0.4")


# ---------------------------------------------------------------- several partial fills completing one order

def test_multiple_partial_fills_complete_one_order_with_exact_cash(writes_enabled):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4", "100.03")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", filled="0.4")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4", "100.03"), act("A2", "0.6", "100.01", cum="1")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "filled", filled="1")),
    ])
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    lab.poll()
    lab.poll()
    st = lab.state()
    o = st["orders"][r["order_id"]]
    assert o.state == L.FILLED and o.filled_qty == 1 and o.remaining_qty == 0 and o.exec_ids == ["A1", "A2"]
    assert st["flags"]["fractional_unsupported"] is False                          # whole again: no longer blocked
    expected = (Decimal(100000) - Decimal("0.4") * Decimal("100.03") - Decimal("0.6") * Decimal("100.01")
                - Decimal(repr(BASE.commission_per_order)))
    assert st["cash"] == round(float(expected), 6)
    assert o.avg_fill_price == round(float((Decimal("0.4") * Decimal("100.03") + Decimal("0.6") * Decimal("100.01"))), 6)


def test_whole_share_partial_fills_still_work(writes_enabled):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new", qty="40")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "15"), act("A2", "25", cum="40")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "filled", qty="40", filled="40")),
    ])
    r = lab.request_entry("SYN", 40, 100.0, 0.5)
    lab.poll()
    o = lab.state()["orders"][r["order_id"]]
    assert o.state == L.FILLED and o.filled_qty == 40 and not lab.state()["flags"]["fractional_unsupported"]


# ---------------------------------------------------------------- cash and exposure from exact quantities

def test_cash_exposure_and_equity_use_exact_quantities(writes_enabled):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4", "100.03")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", filled="0.4")),
    ])
    lab.request_entry("SYN", 1, 100.0, 0.5)
    lab.poll()
    lab.mark("SYN", 100.1)
    st = lab.state()
    assert st["positions"]["SYN"]["value"] == float(Decimal("0.4") * Decimal("100.1"))          # 40.04
    assert st["pending_exposure"] == float(Decimal("0.6") * Decimal("100.1"))                     # 60.06
    assert st["gross_exposure"] == round(float(Decimal("0.4") * Decimal("100.1")) +
                                         float(Decimal("0.6") * Decimal("100.1")), 6)
    cash = Decimal(100000) - Decimal("0.4") * Decimal("100.03") - Decimal(repr(BASE.commission_per_order))
    assert st["cash"] == round(float(cash), 6)
    assert abs(st["equity"] - (float(cash) + 40.04)) < 1e-9


# ---------------------------------------------------------------- duplicates

def test_duplicate_fractional_updates_are_applied_once(writes_enabled):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4"), act("A1", "0.4")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", filled="0.4")),
    ])
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    lab.poll()
    # the same execution arrives again, as reconciliation would deliver it
    lab._evt("fill", {"exec_id": "A1", "qty": Decimal("0.4"), "price": 100.03, "via": "repeat"}, r["order_id"],
             "fill:A1", source="broker")
    o = lab.state()["orders"][r["order_id"]]
    assert o.filled_qty == Decimal("0.4") and o.exec_ids == ["A1"] and len(lab.ledger.duplicates()) == 1


# ---------------------------------------------------------------- reconciliation with fractional positions and orders

def test_reconciliation_compares_exact_fractional_positions_and_open_orders(writes_enabled):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", filled="0.4")),
        # reconciliation
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", filled="0.4")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4")]),
        ("GET", "/v2/positions", 200, [{"symbol": "SYN", "qty": "0.4", "side": "long"}]),
        ("GET", "/v2/orders", 200, [order("B-1", "partially_filled", filled="0.4"),
                                    order("F-9", "new", qty="0.6", cid="manual-xyz")]),
        ("GET", "/v2/account", 200, {"cash": "99959.988", "status": "ACTIVE"}),
    ])
    lab.request_entry("SYN", 1, 100.0, 0.5)
    lab.poll()
    rec = lab.reconcile()
    assert rec["ok"] is False                                  # the manual (foreign) order is a discrepancy, by design
    assert rec["positions_match"] is True and not any(d["kind"] == "position" for d in rec["discrepancies"])
    assert rec["broker_positions"] == {"SYN": Decimal("0.4")} and rec["local_positions"] == {"SYN": Decimal("0.4")}
    foreign = [d for d in rec["discrepancies"] if d["kind"] == "foreign_order"]
    assert foreign and foreign[0]["qty"] == Decimal("0.6")                       # exact, not 0
    assert lab.request_entry("SYN", 1, 100.0, 0.5)["submitted"] is False          # still blocked


def test_a_fractional_broker_position_is_never_dropped_as_flat():
    t = FixtureTransport([("GET", "/v2/positions", 200, [{"symbol": "SYN", "qty": "0.4"}, {"symbol": "ZZZ", "qty": "0"}])])
    assert AlpacaPaperOrderAdapter(t).positions() == {"SYN": Decimal("0.4")}    # old code returned {}


# ---------------------------------------------------------------- malformed quantities: an explicit failure

@pytest.mark.parametrize("bad", ["abc", "", None, "NaN", "1e3", "-0.4", "0"])
def test_malformed_fill_quantity_fails_explicitly_without_stopping_other_updates(writes_enabled, bad):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new", qty="2")),
        # one bad record next to a valid one in the same answer
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", bad), act("A2", "1", cum="1")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", qty="2", filled="1")),
        # later the broker reports the same execution A1 correctly
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4"), act("A2", "1", cum="1")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", qty="2", filled="1.4")),
    ])
    r = lab.request_entry("SYN", 2, 100.0, 0.5)
    p = lab.poll()
    st = lab.state()
    o = st["orders"][r["order_id"]]
    assert p["ok"] is True and o.exec_ids == ["A2"] and o.filled_qty == 1          # the valid update is ingested
    if bad == "0":                                       # parses, but a zero-quantity execution is not applicable
        assert any("not positive" in d["note"] for d in st["discrepancies"])
    else:
        bad_ev = [e for e in lab.ledger.events() if e["kind"] == "broker_data_invalid"]
        assert len(bad_ev) == 1 and "MALFORMED BROKER QUANTITY" in bad_ev[0]["payload"]["error"]
    blocked = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert blocked["submitted"] is False and any("reconciliation required" in x for x in blocked["reasons"])
    if bad != "0":
        lab.poll()                                       # never marked seen: the corrected execution is applied
        o = lab.state()["orders"][r["order_id"]]
        assert o.filled_qty == Decimal("1.4") and sorted(o.exec_ids) == ["A1", "A2"]


def test_a_malformed_record_repeated_by_the_broker_is_reported_once_and_later_fills_still_arrive(writes_enabled):
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new", qty="3")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "x")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "new", qty="3")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "x"), act("A2", "1", cum="1")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", qty="3", filled="1")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "x"), act("A2", "1"), act("A3", "1", cum="2")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", qty="3", filled="2")),
    ])
    r = lab.request_entry("SYN", 3, 100.0, 0.5)
    for _ in range(3):
        assert lab.poll()["ok"] is True
    o = lab.state()["orders"][r["order_id"]]
    assert o.exec_ids == ["A2", "A3"] and o.filled_qty == 2                        # later broker updates ingested
    assert sum(1 for e in lab.ledger.events() if e["kind"] == "broker_data_invalid") == 1
    assert lab.state()["flags"]["reconciliation_required"] is True                 # still blocking, still visible


# ---------------------------------------------------------------- fractional exposure is never "flat", "protected" or "complete"

def fractional_lab():
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "canceled", filled="0.4")),
    ])
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    lab.poll()
    return lab, t, r


def test_fractional_exposure_is_never_flat_protected_or_stop_complete(writes_enabled):
    lab, t, r = fractional_lab()
    st = lab.state()
    assert st["positions"] and st["positions"]["SYN"]["qty"] == Decimal("0.4")              # not flat
    prot = st["protection"][0]
    assert prot["protected_qty"] == 0 and prot["unprotected_qty"] == Decimal("0.4")          # not protected
    rep = lab.emergency_stop("test with a fractional position")
    assert rep["overall"] == "INCOMPLETE"
    assert any(u.startswith("UNSUPPORTED FRACTIONAL QUANTITY") and "OWNER ACTION REQUIRED" in u for u in rep["unresolved"])
    assert any(s["step"] == "Reduce or close exposure" and s["status"] != "NOT NEEDED" for s in rep["steps"])
    att = [x for x in lab.attention() if "UNSUPPORTED FRACTIONAL" in x["what"]]
    assert att and "Alpaca's paper dashboard" in att[0]["action"] and "UNRESOLVED" in att[0]["action"]


def test_matching_broker_figures_do_not_resolve_a_fractional_position(writes_enabled):
    lab, t, r = fractional_lab()
    t.script += [
        ("GET", "/v2/positions", 200, [{"symbol": "SYN", "qty": "0.4"}]),
        ("GET", "/v2/orders", 200, []),
        ("GET", "/v2/account", 200, {"cash": str(lab.state()["cash"])}),
    ]
    rec = lab.reconcile()
    assert rec["positions_match"] is True                                         # broker and ledger agree ...
    st = lab.state()
    assert st["flags"]["fractional_unsupported"] is True                         # ... but it is still unresolved
    blocked = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert blocked["submitted"] is False and any(x.startswith("UNSUPPORTED FRACTIONAL") for x in blocked["reasons"])


def test_the_api_carries_exact_strings_next_to_display_numbers(writes_enabled):
    lab, t, r = fractional_lab()
    from trading.execution_lab.ledger import order_dict
    view = Q.jsonable({"order": order_dict(lab.state()["orders"][r["order_id"]]),
                       "positions": lab.state()["positions"], "protection": lab.state()["protection"]})
    o = view["order"]
    assert o["filled_qty"] == 0.4 and o["filled_qty_exact"] == "0.4"
    assert o["cancelled_qty_exact"] == "0.6" and o["qty"] == 1 and o["qty_exact"] == "1"
    assert view["positions"]["SYN"]["qty_exact"] == "0.4"
    assert view["protection"][0]["unprotected_qty_exact"] == "0.4"
    json.dumps(view)                                                              # plain JSON, no Decimal left


def test_malformed_position_quantity_fails_reconciliation_explicitly(writes_enabled):
    lab, a, t = lab_with([
        ("GET", "/v2/positions", 200, [{"symbol": "SYN", "qty": "n/a"}]),
    ])
    rec = lab.reconcile()
    assert rec["ok"] is False and "MALFORMED BROKER QUANTITY" in rec["error"]
    kinds = [e["kind"] for e in lab.ledger.events()]
    assert "broker_data_invalid" in kinds and "reconciliation_failed" in kinds
    assert lab.state()["flags"]["reconciliation_required"] is True


def test_an_invalid_quantity_already_in_the_ledger_blocks_instead_of_counting_as_zero():
    lab, a, t = lab_with([])
    lab.ledger.append("intent:X", "2030-06-03T14:05:00+00:00", "intent_created", "local",
                      {"symbol": "SYN", "side": "buy", "qty": 1, "ref_price": 100.0, "purpose": "entry"}, "X", "v")
    lab.ledger.append("fill:Z", "2030-06-03T14:05:01+00:00", "fill", "broker",
                      {"exec_id": "Z", "qty": "garbage", "price": 100.0}, "X", "v")
    st = lab.state()
    assert st["orders"]["X"].filled_qty == 0 and st["flags"]["reconciliation_required"] is True
    assert any(d["kind"] == "invalid_quantity" for d in st["discrepancies"])


# ---------------------------------------------------------------- restart in a genuinely fresh process

CHILD = r"""
import json, sys
from datetime import datetime, timezone
from trading.execution_lab import ledger as L
from trading.execution_lab import quantity as Q
from trading.execution_lab.lab import Clock, Lab, LabConfig
from trading.execution_lab.policy import LAB_TEST_POLICY
from trading.paper_adapter.alpaca_orders import AlpacaPaperOrderAdapter, FixtureTransport
cid = sys.argv[2]
def order(status, filled, qty="1", c=cid, oid="B-1"):
    return {"id": oid, "client_order_id": c, "status": status, "symbol": "SYN", "side": "buy", "qty": qty,
            "filled_qty": filled, "type": "limit", "time_in_force": "day", "order_class": "simple", "legs": None}
fill = {"id": "A1", "order_id": "B-1", "qty": "0.4", "price": "100.03", "cum_qty": "0.4"}
t = FixtureTransport([
    ("GET", "/v2/orders:by_client_order_id", 200, order("partially_filled", "0.4")),
    ("GET", "/v2/account/activities/FILL", 200, [fill]),
    ("GET", "/v2/positions", 200, [{"symbol": "SYN", "qty": "0.4"}]),
    ("GET", "/v2/orders", 200, [order("partially_filled", "0.4")]),
    ("GET", "/v2/account", 200, {"cash": "99959.988"}),
])
lab = Lab(L.Ledger(sys.argv[1]), AlpacaPaperOrderAdapter(t), Clock(datetime(2030, 6, 3, 15, 0, tzinfo=timezone.utc)),
          LabConfig(), restart=True, policy=LAB_TEST_POLICY)
before = Q.text(lab.state()["orders"][cid].filled_qty)
rec = lab.reconcile()
st = lab.state()
entry = lab.request_entry("SYN", 1, 100.0, 0.5)
print(json.dumps({"before": before, "after": Q.text(st["orders"][cid].filled_qty), "rec_ok": rec["ok"],
                  "match": rec["positions_match"], "pos": Q.text(st["positions"]["SYN"]["qty"]),
                  "exec_ids": st["orders"][cid].exec_ids, "dups": len(lab.ledger.duplicates()),
                  "entry": entry["reasons"], "posts": [r for r in t.requests if r["method"] != "GET"],
                  "pid": __import__("os").getpid()}))
"""


def test_fresh_process_restart_keeps_the_exact_quantity_and_reconciles(writes_enabled, tmp_path):
    db = str(tmp_path / "ledger.sqlite")
    lab, a, t = lab_with([
        ("POST", "/v2/orders", 200, order("B-1", "new")),
        ("GET", "/v2/account/activities/FILL", 200, [act("A1", "0.4")]),
        ("GET", "/v2/orders:by_client_order_id", 200, order("B-1", "partially_filled", filled="0.4")),
    ], ledger=L.Ledger(db))
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    lab.poll()
    lab.ledger.close()
    env = {k: v for k, v in os.environ.items() if k not in ("ORDER_SUBMISSION_ENABLED", "TRADING_MODE",
                                                            "APCA_API_KEY_ID", "APCA_API_SECRET_KEY")}
    env["PYTHONPATH"] = str(ROOT)
    p = subprocess.run([sys.executable, "-c", CHILD, db, r["order_id"]], env=env, capture_output=True, text=True,
                       timeout=120, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["pid"] != os.getpid()
    assert out["before"] == "0.4" and out["after"] == "0.4" and out["pos"] == "0.4"
    assert out["exec_ids"] == ["A1"] and out["dups"] == 1                          # re-delivered once, applied once
    assert out["rec_ok"] is True and out["match"] is True
    assert any(x.startswith("UNSUPPORTED FRACTIONAL QUANTITY") for x in out["entry"]) and out["posts"] == []
