"""Session limits (position, open orders, exposure, test loss, entry budget and reserved cleanup capacity), OFFLINE.

Synthetic instrument SYN, synthetic prices, the fake broker (and once the simulated Alpaca paper API). Every limit value
here is a SYNTHETIC test value, not a proposal and not approved. No network; the real order guard is never relaxed."""

import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from trading.execution_lab import intended_account
from trading.execution_lab import ledger as L
from trading.execution_lab import session_limits as SL
from trading.execution_lab.fake_broker import FakeBroker
from trading.execution_lab.lab import Clock, Lab, LabConfig
from trading.execution_lab.policy import LAB_TEST_POLICY
from trading.execution_lab.session_limits import SessionLimits, UNSET_LIMITS

T0 = datetime(2030, 6, 3, 14, 5, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]
SYN = "LAB TEST VALUE (synthetic, not approved)"


def lim(**kw):
    base = dict(max_position_shares=5, max_open_orders=5, max_gross_notional=10_000.0, test_loss_limit=5.0,
                max_cleanup_orders=10, max_cancel_requests=10, label=SYN)
    base.update(kw)
    return SessionLimits(**base)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("test attempted a network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def mk(limits, ledger=None, broker=None, **kw):
    b = broker or FakeBroker()
    lab = Lab(ledger or L.Ledger(), b, Clock(T0), LabConfig(), policy=LAB_TEST_POLICY, session_limits=limits, **kw)
    lab.mark("SYN", 100.0)
    return lab, b


def filled_entry(lab, b, qty=1, price=100.0, exec_id="F1"):
    r = lab.request_entry("SYN", qty, price, 0.5)
    assert r["submitted"] is True, r
    b.fill(r["order_id"], exec_id, qty, price)
    lab.poll()
    return r["order_id"]


# ---------------------------------------------------------------- unset values

def test_nothing_is_approved_by_default():
    assert UNSET_LIMITS.missing() == list(SL.MEANING) and UNSET_LIMITS.label == "UNSET"
    assert all(row["status"] == "UNSET" and row["decision"] == "S1" for row in UNSET_LIMITS.table())


def test_unset_limits_block_every_entry_and_nothing_is_sent():
    lab, b = mk(UNSET_LIMITS)
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    unset = [x for x in r["reasons"] if x.startswith("SESSION LIMIT UNSET")]
    assert r["submitted"] is False and len(unset) == len(SL.MEANING)
    assert lab.state()["orders"][r["order_id"]].state == L.BLOCKED and b.submit_calls == {}


def test_invalid_values_block_entries():
    lab, b = mk(lim(max_position_shares=0, test_loss_limit=-1.0))
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r["submitted"] is False and sum("SESSION LIMIT INVALID" in x for x in r["reasons"]) == 2
    assert b.submit_calls == {}


def test_unset_totals_never_block_risk_reducing_writes():
    st = L.derive([], 100_000.0)
    assert SL.budget_reasons(st, [], UNSET_LIMITS, 100_000.0, "order") == []
    assert SL.budget_reasons(st, [], UNSET_LIMITS, 100_000.0, "cancel") == []


# ---------------------------------------------------------------- caps on new entries (pending and unknown count)

def test_position_cap_counts_pending_entries():
    lab, b = mk(lim(max_position_shares=2))
    assert lab.request_entry("SYN", 2, 99.0, 0.5)["submitted"] is True          # resting, not filled
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r["submitted"] is False and any("position 2 + 1 SYN shares > max_position_shares 2" in x for x in r["reasons"])
    assert len(b.submit_calls) == 1


def test_open_order_cap_counts_unknown_outcomes():
    lab, b = mk(lim(max_open_orders=1))
    b.script_submit("lost_after_record")                    # the broker has it; we never heard back
    u = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert u["submitted"] == "unknown"
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r["submitted"] is False and any("1 open order(s) + 1 > max_open_orders 1" in x for x in r["reasons"])
    assert len(b.submit_calls) == 1


def test_gross_exposure_cap():
    lab, b = mk(lim(max_gross_notional=250.0))
    r = lab.request_entry("SYN", 3, 100.0, 0.5)
    assert r["submitted"] is False and any("> max_gross_notional 250.0" in x for x in r["reasons"])
    assert lab.request_entry("SYN", 2, 100.0, 0.5)["submitted"] is True
    r2 = lab.request_entry("SYN", 1, 100.0, 0.5)                                # 200 pending + 100 > 250
    assert r2["submitted"] is False and any("exposure 200.00 + 100.00" in x for x in r2["reasons"])


# ---------------------------------------------------------------- test-loss limit: a stop condition

def test_loss_limit_breach_stops_the_session_but_an_exit_is_still_allowed():
    lab, b = mk(lim(test_loss_limit=5.0))
    filled_entry(lab, b, qty=1, price=100.0)
    lab.mark("SYN", 98.0)
    assert lab.state()["flags"]["emergency_stop"] is False                       # loss about 2: below the limit
    lab.mark("SYN", 94.0)                                                        # loss about 6: breach
    st = lab.state()
    assert st["flags"]["emergency_stop"] is True
    why = next(e for e in lab.ledger.events() if e["kind"] == "emergency_stop")["payload"]["why"]
    assert why.startswith("SESSION LIMIT BREACH: test-loss limit reached")
    r = lab.request_entry("SYN", 1, 94.0, 0.5)
    assert r["submitted"] is False and any(x.startswith("TEST-LOSS LIMIT REACHED") for x in r["reasons"])
    assert lab.exit_position("SYN", 1, 94.0, "test-loss limit")["submitted"] is True     # risk-reducing: allowed


def test_unmarked_position_makes_loss_unmeasurable_and_blocks_entries_without_a_false_breach():
    lab, b = mk(lim())
    r = lab.request_entry("ZZZ", 1, 50.0, 0.5)                                   # no mark ever recorded for ZZZ
    b.fill(r["order_id"], "Z1", 1, 50.0)
    lab.poll()
    assert lab.state()["flags"]["emergency_stop"] is False
    r2 = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r2["submitted"] is False and any(x.startswith("TEST LOSS UNMEASURABLE") for x in r2["reasons"])


def test_send_time_recheck_blocks_an_entry_after_the_loss_limit_is_reached():
    lab, b = mk(lim(test_loss_limit=5.0))
    filled_entry(lab, b)
    real = lab.entry_check

    def check_then_price_drop(*args, **kw):
        out = real(*args, **kw)
        lab.ledger.append("late-mark", lab.clock.iso(), "mark", "local", {"symbol": "SYN", "price": 90.0}, None, lab.cv)
        return out                                   # the mark arrives between validation and sending
    lab.entry_check = check_then_price_drop
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    ev = [e for e in lab.ledger.events() if e["order_id"] == r["order_id"]]
    assert r["submitted"] is False and [e["kind"] for e in ev][-2:] == ["validated", "blocked"]
    assert "send-time" in ev[-1]["payload"]["stage"] and any(x.startswith("TEST-LOSS") for x in r["reasons"])
    assert len(b.submit_calls) == 1


# ---------------------------------------------------------------- the reserved cleanup budgets (exits, protective stops, cancels)

def test_cleanup_order_budget_counts_exits_only_and_refuses_beyond_it_with_escalation():
    lab, b = mk(lim(max_cleanup_orders=2))
    filled_entry(lab, b)                                                         # an entry: not a cleanup order
    ex1 = lab.exit_position("SYN", 1, 101.0, "resting exit")                     # cleanup 1 (not filled)
    assert ex1["submitted"] is True
    assert lab.cancel(ex1["order_id"], "replace")["requested"] is True
    b.confirm_cancel(ex1["order_id"], "c1")
    lab.poll()
    ex2 = lab.exit_position("SYN", 1, 100.0, "second try")                       # cleanup 2: the last one authorized
    assert ex2["submitted"] is True
    lab.cancel(ex2["order_id"], "replace again")
    b.confirm_cancel(ex2["order_id"], "c2")
    lab.poll()
    calls = dict(b.submit_calls)
    ex3 = lab.exit_position("SYN", 1, 100.0, "third try")
    assert ex3["submitted"] is False and "ESCALATED TO THE OWNER" in ex3["reasons"][0]
    assert "UNRESOLVED" in ex3["reasons"][0] and lab.state()["positions"]["SYN"]["qty"] == 1   # never claimed resolved
    assert b.submit_calls == calls                                               # nothing sent
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r["submitted"] is False and any(x.startswith("RESERVED CLEANUP CAPACITY") for x in r["reasons"])


def test_cancel_budget_refuses_and_records_without_calling_the_broker():
    lab, b = mk(lim(max_cancel_requests=4))        # stop_after_fill policy: each working entry reserves 2 cancels
    a = lab.request_entry("SYN", 1, 99.0, 0.5)
    c = lab.request_entry("SYN", 1, 98.0, 0.5)
    assert a["submitted"] is True and c["submitted"] is True
    for i in range(4):                                # repeated requests for the same order spend the whole budget
        assert lab.cancel(a["order_id"], f"request {i + 1}")["requested"] is True
    r = lab.cancel(c["order_id"], "second order")
    assert r["requested"] is False and r["status"].startswith("REFUSED: AUTHORIZED BUDGET EXHAUSTED")
    assert c["order_id"] not in b.cancel_calls
    assert any(e["kind"] == "cancel_refused" and e["order_id"] == c["order_id"] for e in lab.ledger.events())


def test_exhausted_cleanup_shows_position_and_open_orders_together_and_keeps_observing():
    lab, b = mk(lim(max_cleanup_orders=2, max_cancel_requests=2))
    filled_entry(lab, b)                                                         # 1 SYN held
    e1 = lab.exit_position("SYN", 1, 101.0, "exit 1")                            # cleanup 1 of 2
    lab.cancel(e1["order_id"], "no fill")                                        # cancel 1 of 2
    b.confirm_cancel(e1["order_id"], "c1")
    lab.poll()
    e2 = lab.exit_position("SYN", 1, 101.0, "exit 2")                            # cleanup 2 of 2
    assert lab.cancel(e2["order_id"], "no fill")["requested"] is True            # cancel 2 of 2: NOT yet confirmed
    calls_submit, calls_cancel = dict(b.submit_calls), dict(b.cancel_calls)
    r = lab.cancel(e2["order_id"], "try again")                                  # budget used up
    assert r["requested"] is False and "AUTHORIZED BUDGET EXHAUSTED" in r["status"]
    assert b.submit_calls == calls_submit and b.cancel_calls == calls_cancel     # nothing beyond the authorization
    item = next(x for x in lab.attention() if x["what"].startswith("CLEANUP CAPACITY EXHAUSTED"))
    assert item["positions"] == {"SYN": {"qty": 1}}
    states = {o["order_id"]: o["state"] for o in item["open_orders"]}
    assert states[e2["order_id"]] == L.CANCEL_PENDING                            # never assumed cancelled
    assert "NOT finished, NOT flat, NOT safe" in item["action"]
    assert "first inspect every order" in item["action"]
    assert "never place a replacement exit while an earlier sell may still be working" in item["action"]
    rep = lab.emergency_stop("owner")
    assert rep["overall"] == "INCOMPLETE" and any("CLEANUP CAPACITY EXHAUSTED" in u for u in rep["unresolved"])
    # read-only observation continues: the pending exit fills after all (a race), and it is ingested
    b.fill(e2["order_id"], "X2", 1, 101.0)
    assert lab.poll()["ok"] is True
    st = lab.state()
    assert st["orders"][e2["order_id"]].state == L.FILLED and not st["positions"]
    assert lab.reconcile()["ok"] is True                                          # reconciliation still runs (GET only)
    assert not [x for x in lab.attention() if x["what"].startswith("CLEANUP CAPACITY EXHAUSTED")]


# ---------------------------------------------------------------- regression: entries never use cleanup capacity

def test_regression_D1_an_entry_cannot_use_the_order_capacity_its_exit_needs():
    """Before 2026-11-12 one shared order budget let the last entry take the slot its own exit needed."""
    lab, b = mk(lim(max_cleanup_orders=2))         # stop_after_fill: 1 exit + 1 protective order reserved per entry
    oid = filled_entry(lab, b)
    assert lab.exit_position("SYN", 1, 100.0, "cleanup")["submitted"] is True   # the reserved exit is still there
    lab2, b2 = mk(lim(max_cleanup_orders=2))
    filled_entry(lab2, b2)                                                       # SYN held: its exit is reserved
    r = lab2.request_entry("QQQ", 1, 100.0, 0.5)                                 # a 2nd symbol would need a 2nd exit
    assert r["submitted"] is False and any(x.startswith("RESERVED CLEANUP CAPACITY") for x in r["reasons"])
    assert oid and len(b2.submit_calls) == 1


def test_regression_D2_planned_cancels_cannot_leave_a_working_entry_uncancellable():
    """Before 2026-11-12 a planned cancel could spend the last request, so the emergency stop could not cancel the
    second working entry, and the report called the first one's delivered request 'NOT DELIVERED'."""
    lab, b = mk(lim(max_cancel_requests=4))        # stop_after_fill: entry cancel + stop cancel reserved per entry
    a = lab.request_entry("SYN", 1, 99.0, 0.5)                                   # working: 2 cancels reserved
    c = lab.request_entry("SYN", 1, 98.0, 0.5)                                   # working: 4 reserved, 0 spare
    assert a["submitted"] is True and c["submitted"] is True
    d = lab.request_entry("SYN", 1, 97.0, 0.5)                                   # a 3rd would need a 3rd cancel
    assert d["submitted"] is False and any(x.startswith("RESERVED CLEANUP CAPACITY") for x in d["reasons"])
    assert lab.cancel(a["order_id"], "planned")["requested"] is True
    rep = lab.emergency_stop("test")
    rows = {r["order_id"]: r for r in rep["cancellations"]}
    assert rows[a["order_id"]]["requested"] == "DELIVERED"                       # earlier request, not re-sent
    assert rows[c["order_id"]]["requested"] == "DELIVERED"                       # the reserve made it possible
    assert b.cancel_calls.get(a["order_id"]) == 1
    assert not any("NOT DELIVERED" in u for u in rep["unresolved"])
    assert any("PENDING" in u for u in rep["unresolved"])                        # unconfirmed: still unresolved


def test_refused_emergency_cancel_is_reported_unresolved_with_its_reason():
    lab, b = mk(lim(max_cancel_requests=2))
    a = lab.request_entry("SYN", 1, 99.0, 0.5)
    assert a["submitted"] is True
    for i in range(2):     # two earlier requests the broker rejected (synthetic) spend the budget
        lab.ledger.append(f"rejected-{i}", lab.clock.iso(), "cancel_rejected", "broker", {"reason": "synthetic"},
                          a["order_id"], lab.cv)
    rep = lab.emergency_stop("test")
    row = rep["cancellations"][0]
    assert row["confirmation"].startswith("NOT DELIVERED: REFUSED: AUTHORIZED BUDGET EXHAUSTED")
    assert any("NOT DELIVERED" in u for u in rep["unresolved"]) and rep.get("complete") is not True


def test_partial_fill_reserves_both_a_cancel_and_an_exit():
    lab, b = mk(lim(max_cleanup_orders=2, max_cancel_requests=2))
    r = lab.request_entry("SYN", 4, 100.0, 0.5)
    assert r["submitted"] is True
    b.fill(r["order_id"], "P1", 1, 100.0)                                        # 1 of 4 filled, still working
    lab.poll()
    need = SL.cleanup_need(lab.state(), protection_method="stop_after_fill")
    assert need["exit_orders"] == 1 and need["protect_orders"] == 1 and need["cancels"] == 2   # cancel + stop cancel
    r2 = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r2["submitted"] is False and any(x.startswith("RESERVED CLEANUP CAPACITY") for x in r2["reasons"])
    assert lab.cancel(r["order_id"], "cleanup")["requested"] is True              # the reserved cancel works
    b.fill(r["order_id"], "P2", 1, 100.0)                                        # race: a fill before the cancel lands
    b.confirm_cancel(r["order_id"], "cx")
    lab.poll()
    assert lab.exit_position("SYN", 2, 100.0, "flatten")["submitted"] is True     # the reserved exit works


def test_unknown_outcome_entry_is_counted_for_cleanup():
    lab, b = mk(lim())
    b.script_submit("lost_after_record")
    u = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert u["submitted"] == "unknown"
    need = SL.cleanup_need(lab.state())
    assert u["order_id"] in need["working_entries"]                              # it may be working or filled
    assert need["cancels"] == 1 and need["exit_orders"] == 1


def test_stop_after_fill_protection_reserves_its_own_order_and_cancel():
    lab, b = mk(lim(max_cleanup_orders=1))                                       # LAB_TEST_POLICY: stop_after_fill
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r["submitted"] is False and any(x.startswith("RESERVED CLEANUP CAPACITY: after this entry, cleaning up "
                                                         "could need 2") for x in r["reasons"])
    lab2, b2 = mk(lim(max_cleanup_orders=2, max_cancel_requests=2))
    assert lab2.request_entry("SYN", 1, 100.0, 0.5)["submitted"] is True


def test_scenarios_without_session_limits_are_unchanged():
    lab = Lab(L.Ledger(), FakeBroker(), Clock(T0), LabConfig(), policy=LAB_TEST_POLICY)
    lab.mark("SYN", 100.0)
    assert lab.request_entry("SYN", 1, 100.0, 0.5)["submitted"] is True and lab.enforce_session_limits() == []


# ---------------------------------------------------------------- through the paper adapter over the simulated API

def test_limits_apply_through_the_paper_adapter_over_the_simulated_api():
    from trading.paper_adapter import controls as C
    from trading.paper_adapter.alpaca_orders import AlpacaPaperOrderAdapter
    from trading.paper_adapter.simulated import SIMULATED_ACCOUNT_ID, SimulatedPaperTransport, simulated_only_guard

    class Off:
        on, reason = False, ""

    b = FakeBroker()
    tr = SimulatedPaperTransport(b)
    a = AlpacaPaperOrderAdapter(tr, guard=simulated_only_guard(tr))
    ref = intended_account.account_ref(SIMULATED_ACCOUNT_ID)
    lab, _ = mk(lim(max_position_shares=1), broker=a, entry_controls=C.EntryControls(tr, ref, lambda: Off()))
    assert lab.request_entry("SYN", 1, 99.0, 0.5)["submitted"] is True
    r = lab.request_entry("SYN", 1, 100.0, 0.5)
    assert r["submitted"] is False and any("max_position_shares 1" in x for x in r["reasons"])
    assert len([q for q in tr.requests if q["method"] == "POST"]) == 1


# ---------------------------------------------------------------- a genuinely fresh process sees the same totals

CHILD = r"""
import json, sys
from datetime import datetime, timezone
from trading.execution_lab import ledger as L
from trading.execution_lab.fake_broker import FakeBroker
from trading.execution_lab.lab import Clock, Lab, LabConfig
from trading.execution_lab.policy import LAB_TEST_POLICY
from trading.execution_lab.session_limits import SessionLimits
d = sys.argv[1]
lim = SessionLimits(max_position_shares=5, max_open_orders=5, max_gross_notional=10000.0, test_loss_limit=5.0,
                    max_cleanup_orders=2, max_cancel_requests=10, label="LAB TEST VALUE (synthetic, not approved)")
b = FakeBroker.load(d + "/broker.json")
lab = Lab(L.Ledger(d + "/ledger.sqlite"), b, Clock(datetime(2030, 6, 3, 15, 0, tzinfo=timezone.utc)), LabConfig(),
          restart=True, policy=LAB_TEST_POLICY, session_limits=lim)
blocked_before = lab.request_entry("SYN", 1, 100.0, 0.5)
rec = lab.reconcile()
e1 = lab.exit_position("SYN", 1, 100.0, "flatten one share")          # cleanup order 1 of 2
b.fill(e1["order_id"], "X1", 1, 100.0); lab.poll()
e2 = lab.exit_position("SYN", 1, 101.0, "resting exit")                # cleanup order 2 of 2 (does not fill)
lab.cancel(e2["order_id"], "replace"); b.confirm_cancel(e2["order_id"], "cx"); lab.poll()
exit_ = {"submitted": e1["submitted"] is True and e2["submitted"] is True}
calls_after_exit = dict(b.submit_calls)
entry = lab.request_entry("SYN", 1, 100.0, 0.5)
exit2 = lab.exit_position("SYN", 1, 100.0, "beyond budget")          # 1 share still held, cleanup budget used up
print(json.dumps({"blocked_before": blocked_before["reasons"], "rec_ok": rec["ok"], "entry": entry["reasons"],
                  "exit": exit_["submitted"], "exit2": exit2["reasons"], "calls_same": calls_after_exit == b.submit_calls,
                  "pid": __import__("os").getpid()}))
"""


def test_fresh_process_restart_rebuilds_the_budget_from_the_ledger(tmp_path):
    b = FakeBroker().save_to(str(tmp_path / "broker.json"))
    lab, _ = mk(lim(max_cleanup_orders=2), ledger=L.Ledger(str(tmp_path / "ledger.sqlite")), broker=b)
    filled_entry(lab, b, qty=2)                                                  # an entry, in this process
    lab.ledger.close()
    env = {k: v for k, v in os.environ.items() if k not in ("ORDER_SUBMISSION_ENABLED", "TRADING_MODE",
                                                            "APCA_API_KEY_ID", "APCA_API_SECRET_KEY")}
    env["PYTHONPATH"] = str(ROOT)
    p = subprocess.run([sys.executable, "-c", CHILD, str(tmp_path)], env=env, capture_output=True, text=True,
                       timeout=120, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["pid"] != os.getpid()
    assert any("reconciliation required" in x for x in out["blocked_before"])    # restart: entries wait for reconcile
    assert out["rec_ok"] is True
    assert out["exit"] is True                                                   # cleanup orders 1 and 2 of 2
    assert any(x.startswith("RESERVED CLEANUP CAPACITY") for x in out["entry"])   # rebuilt from the ledger
    assert "ESCALATED TO THE OWNER" in out["exit2"][0] and out["calls_same"] is True
