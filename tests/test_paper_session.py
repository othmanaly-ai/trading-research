"""Supervised paper-session runner (owner approval 2026-11-12, item 16), OFFLINE.

Everything here is SYNTHETIC: the simulated Alpaca paper API over the fake broker, a synthetic instrument, a fake clock,
an authorization file written into a pytest temporary folder (never config/), and limit values labelled
"SYNTHETIC TEST VALUE (not approved)". Real outbound connections are blocked. The real order guard is used; the two
environment flags are set only inside the test process where a test needs writes to be possible."""

import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from trading.execution_lab import intended_account
from trading.execution_lab import ledger as L
from trading.execution_lab.fake_broker import FakeBroker
from trading.execution_lab.policy import ExecutionPolicy
from trading.execution_lab.session_limits import SessionLimits
from trading.paper_adapter import authorization as AUTH
from trading.paper_adapter import session as S
from trading.paper_adapter.simulated import SIMULATED_ACCOUNT_ID, SimulatedPaperTransport

ROOT = Path(__file__).resolve().parents[1]
SYN = "SYNTHETIC TEST VALUE (not approved)"
REF = intended_account.account_ref(SIMULATED_ACCOUNT_ID)
T0 = datetime(2030, 6, 3, 14, 45, tzinfo=timezone.utc)          # 10:45 ET on a Monday (synthetic)
POLICY = ExecutionPolicy(order_type="limit", time_in_force="day", protection_method="stop_after_fill",
                         max_unprotected_seconds=60, unprotected_exceeded_action="block_and_alert",
                         unknown_escalation_seconds=120, cancel_confirm_timeout_seconds=60,
                         emergency_exposure_action="leave_for_owner", max_orders_per_session=2,
                         max_shares_per_order=1, max_notional_per_order=1000.0, label=SYN)
LIMITS = SessionLimits(max_position_shares=1, max_open_orders=1, max_gross_notional=1000.0, test_loss_limit=5.0,
                       max_cleanup_orders=3, max_cancel_requests=3, label=SYN)
SETTINGS = S.TestSettings(symbol="SYN", limit_price_bound_pct=0.1, resting_offset_pct=5.0, stop_distance_pct=1.0,
                          fill_wait_seconds=10.0, entry_cutoff_et="11:15", max_quote_age_seconds=5.0, label=SYN)


def quote_at(w, bid=99.99, ask=100.01, age_s=0.0, **over):
    """A raw latest-quote record stamped age_s seconds before the world's (= broker's) clock. SYNTHETIC."""
    q = {"t": (w.now() - timedelta(seconds=age_s)).isoformat().replace("+00:00", "Z"), "bp": bid, "ap": ask,
         "bs": 100, "as": 100}
    q.update(over)
    return q


def clean_dryrun(date="2030-06-03"):
    """Dry-run evidence with nothing conflicting on `date` (SYNTHETIC)."""
    return lambda: {"runner_processes": [],
                    "snapshot": {"available": True, "today": {"date": date},
                                 "runner": {"run_id": "r-earlier", "session_date": "2030-05-31", "alive": False,
                                            "ended_utc": "2030-05-31T21:20:00+00:00"},
                                 "today_decisions": {"recorded": 0, "expected": 385, "allowed": 0},
                                 "recent_reports": [{"session_date": "2030-05-31", "classification": "PASS"}]}}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("test attempted a real network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def writes_enabled(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("ORDER_SUBMISSION_ENABLED", "true")


def write_auth(tmp: Path, plan: Path, **over) -> Path:
    a = {"schema": 1, "scope": "paper order mechanics, one supervised session (SYNTHETIC TEST FILE)", "plan": str(plan),
         "plan_sha256": AUTH.plan_sha256(plan), "account_ref": REF, "host": AUTH.PAPER_HOST,
         "session_date": "2030-06-03", "window_et": "10:30-11:30", "symbol": "SYN", "order_types": ["limit/day", "stop/day"],
         "max_qty_per_order": 1, "max_position": 1, "max_open_orders": 1, "max_entry_orders": 2, "max_cleanup_orders": 3,
         "max_cancels": 3, "max_notional": 1000.0, "test_loss_limit": 5.0, "max_unprotected_seconds": 60,
         "stop_distance_pct": 1.0, "entry_cutoff_et": "11:15", "max_quote_age_seconds": 5.0,
         "authorized_by": "synthetic test", "authorized_utc": "2030-06-03T13:00:00Z", "expires_utc": "2030-06-03T15:30:00Z"}
    a.update(over)
    p = tmp / "auth.json"
    p.write_text(json.dumps(a), encoding="utf-8")
    return p


class Switch:
    def __init__(self):
        self.on, self.reason = False, "owner test"

    def __call__(self):
        return self


class World:
    """Fake clock plus a tiny market model that acts on the fake broker between polls."""

    def __init__(self, b, *, entry_fill=1, exits_fill=True, confirm_cancels=True, on_sleep=None):
        self.b, self.t, self.n = b, T0, 0
        self.entry_fill, self.exits_fill, self.confirm_cancels, self.on_sleep = entry_fill, exits_fill, confirm_cancels, on_sleep

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)
        self.n += 1
        for cid, o in list(self.b.orders.items()):
            if o.cancel_requested and o.status in ("accepted", "partially_filled") and self.confirm_cancels:
                self.b.confirm_cancel(cid, f"cx-{cid}")
            elif cid.endswith(":0002") and o.status == "accepted" and self.entry_fill:
                self.b.fill(cid, "F2", self.entry_fill, 100.01)
            elif ":exit" in cid and o.status == "accepted" and self.exits_fill and not o.cancel_requested:
                self.b.fill(cid, f"X-{cid[-3:]}", o.qty, 99.99)
        if self.on_sleep:
            self.on_sleep(self)


def make(tmp_path, *, world_kw=None, auth_over=None, policy=POLICY, limits=LIMITS, settings=SETTINGS, ref=REF,
         ledger=None, broker=None, restart=False, kill=None, plan_text="synthetic plan v1", quote_fn=None,
         dryrun=None, observe_cycles=2):
    plan = tmp_path / "plan.md"
    if not plan.exists():
        plan.write_text(plan_text, encoding="utf-8")
    auth = write_auth(tmp_path, plan, **(auth_over or {}))
    b = broker or FakeBroker()
    w = World(b, **(world_kw or {}))
    tr = SimulatedPaperTransport(b, clock_fn=w.now)               # the simulated broker clock is the world clock
    kill = kill or Switch()
    s = S.SupervisedPaperSession(tr, ledger or L.Ledger(), now_fn=w.now, intended=(ref, "synthetic"), kill_reader=kill,
                                 acceptance_reader=lambda: (True, "synthetic"),
                                 quote_fn=quote_fn(w) if quote_fn else (lambda: quote_at(w)), policy=policy,
                                 limits=limits, settings=settings, auth_path=auth, plan_path=plan, sleep_fn=w.sleep,
                                 restart=restart, dryrun_evidence=dryrun or clean_dryrun(),
                                 max_observe_cycles=observe_cycles)
    return s, tr, b, w, kill


def writes(tr):
    return [r for r in tr.requests if r["method"] in ("POST", "DELETE")]


# ---------------------------------------------------------------- nothing approved: everything blocks

def test_unapproved_defaults_block_every_write_and_nothing_is_sent(tmp_path, monkeypatch):
    monkeypatch.delenv("ORDER_SUBMISSION_ENABLED", raising=False)
    b = FakeBroker()
    tr = SimulatedPaperTransport(b)
    s = S.SupervisedPaperSession(tr, L.Ledger(), now_fn=lambda: T0, intended=(REF, "synthetic"), kill_reader=Switch(),
                                 acceptance_reader=lambda: (True, "synthetic"), auth_path=tmp_path / "none.json",
                                 plan_path=tmp_path / "none.md")
    reasons = " | ".join(s.write_reasons())
    for must in ("ORDER GUARD REFUSED", "NO WRITTEN AUTHORIZATION", "POLICY UNSET", "SESSION LIMIT UNSET",
                 "TEST SETTING UNSET"):
        assert must in reasons, must
    rep = s.run()
    assert rep["status"].startswith("NOT STARTED") and writes(tr) == []
    assert S.APPROVED_SETTINGS.missing() and S.APPROVED_SESSION_LIMITS.missing()      # still blank in the code


# ---------------------------------------------------------------- the full scripted session (simulated)

def test_the_scripted_session_runs_end_to_end_and_every_write_passes_the_gate(tmp_path, writes_enabled):
    s, tr, b, w, _ = make(tmp_path)
    gate_calls = []
    real = s.write_gate

    def counted():
        gate_calls.append(len(writes(tr)))
        return real()
    s.adapter.guard = counted
    rep = s.run()
    assert rep["status"].startswith("COMPLETE (mechanics only)"), rep
    assert rep["positions"] == {} and rep["open_orders"] == []
    kinds = [(r["method"], (r["body"] or {}).get("type"), (r["body"] or {}).get("side")) for r in writes(tr)]
    assert kinds == [("POST", "limit", "buy"), ("DELETE", None, None), ("POST", "limit", "buy"), ("POST", "stop", "sell"),
                     ("DELETE", None, None), ("POST", "limit", "sell")]
    assert len(gate_calls) == len(writes(tr))                       # one gate check immediately before each write
    assert all(r["body"]["qty"] == "1" for r in writes(tr) if r["method"] == "POST")
    assert "says nothing about strategy profitability" in rep["note"]


# ---------------------------------------------------------------- the gate: plan hash, account, window, expiry

def test_a_changed_plan_or_another_account_refuses_every_write(tmp_path, writes_enabled):
    s, tr, b, w, _ = make(tmp_path)
    (tmp_path / "plan.md").write_text("synthetic plan v2 (edited after approval)", encoding="utf-8")
    rep = s.run()
    assert rep["status"].startswith("NOT STARTED") and writes(tr) == []
    assert any("PLAN CHANGED" in r for r in s.write_reasons())
    s2, tr2, *_ = make(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, ref="0" * 12)
    assert any("DIFFERENT ACCOUNT" in r for r in s2.write_reasons()) and s2.run()["status"].startswith("NOT STARTED")
    assert writes(tr2) == []


def test_outside_the_window_or_another_day_nothing_is_sent(tmp_path, writes_enabled):
    s, tr, *_ = make(tmp_path, auth_over={"window_et": "11:00-11:30"})
    assert any("OUTSIDE THE AUTHORIZED WINDOW" in r for r in s.write_reasons())
    assert s.run()["status"].startswith("NOT STARTED") and writes(tr) == []
    (tmp_path / "d2").mkdir()
    s2, tr2, *_ = make(tmp_path / "d2", auth_over={"session_date": "2030-06-04"})
    assert any("NOT THE AUTHORIZED DAY" in r for r in s2.write_reasons()) and writes(tr2) == []


def test_expiry_mid_session_stops_writes_keeps_observing_and_never_claims_flat(tmp_path, writes_enabled):
    def expire_after_fill(w):
        if any(o.status == "filled" and o.client_order_id.endswith(":0002") for o in w.b.orders.values()):
            w.t = datetime(2030, 6, 3, 15, 31, tzinfo=timezone.utc)          # past expires_utc
    s, tr, b, w, _ = make(tmp_path, world_kw={"on_sleep": expire_after_fill})
    rep = s.run()
    assert rep["status"].startswith("INCOMPLETE") and rep["positions"] == {"SYN": {"qty": 1, "qty_exact": "1"}}
    assert any("AUTHORIZATION EXPIRED" in str(x) for x in rep["write_refusals"])
    posts_after = [r for r in writes(tr) if (r["body"] or {}).get("side") == "sell"]
    assert posts_after == []                                         # no stop, no exit after expiry
    assert rep["last_reconciliation"] is not None                    # observation continued
    w.b.manual_trade("SYN", "sell", 1, 99.0)                         # the owner closes it by hand afterwards
    s.observe()
    assert s.report()["status"].startswith(("INCOMPLETE", "HALTED"))   # the foreign trade is a discrepancy, not "done"


# ---------------------------------------------------------------- kill switch

def test_kill_switch_after_step_one_stops_new_entries_but_not_cleanup(tmp_path, writes_enabled):
    kill = Switch()

    def flip(w):
        kill.on = True
    s, tr, b, w, _ = make(tmp_path, world_kw={"on_sleep": flip}, kill=kill)
    rep = s.run()
    buys = [r for r in writes(tr) if r["method"] == "POST" and r["body"]["side"] == "buy"]
    assert len(buys) == 1                                            # the second entry never went out
    assert any(r["method"] == "DELETE" for r in writes(tr))           # the cancel (risk-reducing) did
    assert rep["status"].startswith(("HALTED", "INCOMPLETE")) and "KILL SWITCH ON" in rep["halted"]
    assert not rep["status"].startswith("COMPLETE")


# ---------------------------------------------------------------- unknown outcome

def test_unknown_outcome_halts_and_is_never_resubmitted(tmp_path, writes_enabled):
    s, tr, b, w, _ = make(tmp_path, observe_cycles=0)                # no continued observation: the state at the halt
    b.script_submit("accept", "lost_after_record")                   # the 2nd entry's answer is lost
    rep = s.run()
    cid = next(c for c in b.orders if c.endswith(":0002"))
    assert b.submit_calls[cid] == 1
    assert rep["status"].startswith("INCOMPLETE")
    assert any(o["order_id"] == cid for o in rep["open_orders"]) or any(cid in str(a) for a in rep["attention"])


def test_unknown_outcome_is_resolved_only_by_continued_observation_never_by_resending(tmp_path, writes_enabled):
    (tmp_path / "o").mkdir()
    s, tr, b, w, _ = make(tmp_path / "o", observe_cycles=5)
    b.script_submit("accept", "lost_after_record")
    rep = s.run()
    cid = next(c for c in b.orders if c.endswith(":0002"))
    assert b.submit_calls[cid] == 1                                  # never re-sent
    assert rep["status"].startswith("HALTED") and "flat, verified by reconciliation" in rep["status"]
    assert rep["observation"]["ended"].startswith("resolved")         # observation, lookup and the confirmed cancel did it
    assert not rep["status"].startswith("COMPLETE")


# ---------------------------------------------------------------- fractional exposure

def test_fractional_fill_halts_with_exact_quantity_and_owner_action(tmp_path, writes_enabled):
    s, tr, b, w, _ = make(tmp_path, world_kw={"entry_fill": 0.4})
    rep = s.run()
    assert rep["positions"] == {"SYN": {"qty": 0.4, "qty_exact": "0.4"}}
    assert s.lab.state()["positions"]["SYN"]["qty"] == Decimal("0.4")
    assert rep["status"].startswith("INCOMPLETE") and rep["fractional_unsupported"]
    assert any("OWNER ACTION REQUIRED" in a["action"] for a in rep["attention"])
    assert not [r for r in writes(tr) if (r["body"] or {}).get("side") == "sell"]    # no fractional stop or exit


# ---------------------------------------------------------------- exhausted cleanup budget

def test_exhausted_cleanup_budget_lists_everything_open_and_stops_writing(tmp_path, writes_enabled):
    s, tr, b, w, _ = make(tmp_path, world_kw={"exits_fill": False})
    rep = s.run()
    assert rep["status"].startswith("INCOMPLETE") and rep["positions"]["SYN"]["qty_exact"] == "1"
    item = next(a for a in rep["attention"] if a["what"].startswith("CLEANUP CAPACITY EXHAUSTED"))
    assert item["positions"] == {"SYN": {"qty": 1, "qty_exact": "1"}} and item["open_orders"]          # the working exit is listed with the share
    assert "first inspect every order" in item["action"]
    sells = [r for r in writes(tr) if (r["body"] or {}).get("side") == "sell"]
    assert len(sells) == 3                                                    # stop + exit 1 + exit 2, never more
    assert sum(1 for r in writes(tr) if r["method"] == "DELETE") == 3        # never more cancels than authorized


# ---------------------------------------------------------------- restart in a fresh process

CHILD = r"""
import json, sys
from datetime import datetime, timezone
sys.path.insert(0, sys.argv[4])
import test_paper_session as T
from trading.execution_lab import ledger as L
from trading.execution_lab.fake_broker import FakeBroker
from trading.paper_adapter import session as S
from trading.paper_adapter.simulated import SimulatedPaperTransport
b = FakeBroker.load(sys.argv[2])
now = lambda: datetime(2030, 6, 3, 15, 0, tzinfo=timezone.utc)
tr = SimulatedPaperTransport(b, clock_fn=now)
s = S.SupervisedPaperSession(tr, L.Ledger(sys.argv[1]), now_fn=now, intended=(T.REF, "synthetic"),
                             kill_reader=T.Switch(), acceptance_reader=lambda: (True, "synthetic"),
                             quote_fn=None, policy=T.POLICY, limits=T.LIMITS,
                             settings=T.SETTINGS, auth_path=sys.argv[3], plan_path=sys.argv[5], sleep_fn=lambda s: None,
                             restart=True, dryrun_evidence=T.clean_dryrun(), max_observe_cycles=3)
rep = s.run()
print(json.dumps({"status": rep["status"], "positions": rep["positions"],
                  "writes": [r for r in tr.requests if r["method"] != "GET"], "steps": rep["steps"],
                  "observation": rep["observation"], "pid": __import__("os").getpid()}))
"""


def test_restart_in_a_fresh_process_observes_and_never_reruns_the_script(tmp_path, writes_enabled):
    class Crash(Exception):
        pass

    def die_after_fill(w):
        if any(o.status == "filled" and o.client_order_id.endswith(":0002") for o in w.b.orders.values()):
            raise Crash("process killed after the entry filled")
    b = FakeBroker().save_to(str(tmp_path / "broker.json"))
    db = str(tmp_path / "ledger.sqlite")
    s, tr, b, w, _ = make(tmp_path, world_kw={"on_sleep": die_after_fill}, ledger=L.Ledger(db), broker=b)
    with pytest.raises(Crash):
        s.run()
    s.ledger.close()
    env = {k: v for k, v in os.environ.items() if k not in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")}
    env["PYTHONPATH"] = str(ROOT)
    p = subprocess.run([sys.executable, "-c", CHILD, db, str(tmp_path / "broker.json"), str(tmp_path / "auth.json"),
                        str(ROOT / "tests"), str(tmp_path / "plan.md")],
                       env=env, capture_output=True, text=True, timeout=120, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["pid"] != os.getpid()
    assert out["writes"] == [] and out["positions"] == {"SYN": {"qty": 1, "qty_exact": "1"}}            # nothing re-sent; the share is still shown
    assert out["status"].startswith("INCOMPLETE") and out["steps"][0]["step"] == "not_rerun"
    # the restarted process keeps observing (read-only) and says why it stopped; it never ends silently
    assert out["observation"]["cycles"] == 3 and "OUTSTANDING" in out["observation"]["ended"]


# ---------------------------------------------------------------- the real transport behind the session

def test_the_real_transport_class_carries_the_session_through_its_own_gate(tmp_path, writes_enabled):
    """PaperHttpTransport with an injected opener that answers like the simulated API (no network)."""
    import io
    from urllib.parse import parse_qsl, urlsplit
    from trading.paper_adapter.transport import PaperHttpTransport
    b = FakeBroker()
    sim = SimulatedPaperTransport(b)

    class Opener:
        def __init__(self):
            self.urls = []

        def open(self, req, timeout=None):
            u = urlsplit(req.full_url)
            self.urls.append(req.full_url)
            body = json.loads(req.data) if req.data else None
            status, js = sim.request(req.get_method(), u.path, dict(parse_qsl(u.query)) or None, body)

            class R(io.BytesIO):
                def geturl(self_inner):
                    return req.full_url
            r = R(b"" if js is None else json.dumps(js).encode())
            r.status = status
            return r
    op = Opener()
    holder = {}
    tr = PaperHttpTransport(write_gate=lambda: holder["s"].write_gate(), credentials=("K-SYN", "S-SYN"), opener=op)
    plan = tmp_path / "plan.md"
    plan.write_text("synthetic plan v1", encoding="utf-8")
    auth = write_auth(tmp_path, plan)
    w = World(b)
    sim.clock_fn = w.now
    s = S.SupervisedPaperSession(tr, L.Ledger(), now_fn=w.now, intended=(REF, "synthetic"), kill_reader=Switch(),
                                 acceptance_reader=lambda: (True, "synthetic"),
                                 quote_fn=lambda: quote_at(w), policy=POLICY, limits=LIMITS,
                                 settings=SETTINGS, auth_path=auth, plan_path=plan, sleep_fn=w.sleep,
                                 dryrun_evidence=clean_dryrun(), max_observe_cycles=2)
    holder["s"] = s
    rep = s.run()
    assert rep["status"].startswith("COMPLETE (mechanics only)"), rep
    assert op.urls and all(u.startswith("https://paper-api.alpaca.markets/v2/") for u in op.urls)
