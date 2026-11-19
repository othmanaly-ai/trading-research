"""Offline tests for the Execution lab's "Paper test readiness and order path" panel.

Synthetic scenarios and temporary ledgers only. Nothing here contacts a broker or reads the owner's records.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from trading.dashboard import paper_readiness as PR
from trading.execution_lab import ledger as L
from trading.execution_lab import order_path as OP
from trading.execution_lab import scenarios as X
from trading.execution_lab.lab import LabConfig

ROOT = Path(__file__).resolve().parents[1]


def _paths(sid: str) -> dict:
    b = OP.build(X.run(sid)["events"], LabConfig().start_cash)
    return b, {o["order_id"].split(":")[-1]: o for o in b["orders"]}


def _status(o: dict) -> dict:
    return {s: o["stages"][s]["status"] for s in OP.STAGES}


def test_every_scenario_builds_every_stage_from_recorded_events():
    for sid, _, _ in X.SCENARIOS:
        b = OP.build(X.run(sid)["events"], LabConfig().start_cash)
        assert b["stages"] == list(OP.STAGES)
        for o in b["orders"]:
            for s in OP.STAGES:
                st = o["stages"][s]
                assert st["status"] in {OP.DONE, OP.BLOCKED, OP.UNCERTAIN, OP.NOT_REACHED, OP.NOT_APPLICABLE,
                                        OP.UNPROTECTED}
                # a DONE / BLOCKED stage always names the events it came from
                if st["status"] in (OP.DONE, OP.BLOCKED):
                    assert st["events"] and st["at_utc"], (sid, o["order_id"], s)


def test_stop_after_confirmed_fill_is_protected():
    b, o = _paths("s14")
    assert _status(o["0001"])["protection"] == OP.DONE
    assert o["stop1"]["purpose"] == "protect"
    assert not b["exposure"]["unprotected"] and not b["exposure"]["flat"]


def test_unknown_submission_is_uncertain_never_done():
    b, o = _paths("s05")
    s = _status(o["0001"])
    assert s["submission"] == s["acknowledgement"] == s["fills"] == OP.UNCERTAIN
    assert o["0001"]["uncertain"]
    assert o["0001"]["order_id"] in b["exposure"]["uncertain_orders"]
    assert _status(o["0002"])["checks"] == OP.BLOCKED     # no new entry while one is uncertain


def test_broker_reject_and_blocked_checks():
    _, o = _paths("s02")
    s = _status(o["0001"])
    assert s["acknowledgement"] == OP.BLOCKED and s["fills"] == OP.NOT_APPLICABLE
    _, o = _paths("s15")
    for x in o.values():
        s = _status(x)
        assert s["checks"] == OP.BLOCKED and s["submission"] == OP.NOT_APPLICABLE
        assert x["stages"]["checks"]["detail"]


def test_filled_without_stop_is_unprotected_exposure():
    b, o = _paths("s06")
    assert _status(o["0001"])["protection"] == OP.UNPROTECTED
    assert b["exposure"]["unprotected"][0]["unprotected_qty"] > 0
    assert b["last_reconciliation"]["kind"] == "reconciliation_complete"


def test_no_paper_session_says_so(tmp_path):
    p = PR._paper_sessions(tmp_path)
    assert p["status"] == "NONE" and p["sessions"] == []
    assert "No paper session has run" in p["note"]


def test_paper_ledger_is_read_and_kept_separate(tmp_path):
    led = L.Ledger(str(tmp_path / "2030-06-03.sqlite"))
    for e in X.run("s14")["events"]:
        led.append(e["event_id"], e["ts_utc"], e["kind"], e["source"], e["payload"], e["order_id"], e["config_version"])
    led.db.close()
    (tmp_path / "broken.sqlite").write_bytes(b"not a database")
    p = PR._paper_sessions(tmp_path)
    assert p["status"] == "RECORDED"
    by = {s["session"]: s for s in p["sessions"]}
    assert "error" in by["broken"]                         # shown, never skipped silently
    assert len(by["2030-06-03"]["orders"]) == 2
    # opened read-only: the file is unchanged
    assert len(L.Ledger(str(tmp_path / "2030-06-03.sqlite")).events()) == len(X.run("s14")["events"])

    d = PR.collect("s05", paper_records=tmp_path)
    assert d["simulation"]["label"].startswith("SIMULATION") and d["paper"]["label"].startswith("PAPER")
    assert d["simulation"]["scenario"] == "s05" and d["paper"]["status"] == "RECORDED"
    assert not any(b["id"] == "EX14" for b in d["blockers"])


def test_collect_without_paper_session_and_unknown_acceptance(tmp_path, monkeypatch):
    from trading.operations import snapshot
    monkeypatch.setattr(snapshot, "collect", lambda: {"records_visible": False, "available": False, "note": "not visible"})
    d = PR.collect("zz", paper_records=tmp_path)
    assert d["acceptance"]["status"] == "UNKNOWN"
    assert d["next_blocker"]["id"] == "M1" and "UNKNOWN" in d["next_blocker"]["blocker"]
    ids = [b["id"] for b in d["blockers"]]
    assert ids[0] == "M1" and ids[-1] == "EX14"
    assert d["paper"]["status"] == "NONE"
    assert d["simulation"]["scenario"] == "s14"            # unknown scenario id falls back
    assert d["settings"]["all_set"] is True
    assert "does not establish" in d["note"]


def test_acceptance_not_met_names_streak(monkeypatch):
    from trading.operations import snapshot
    monkeypatch.setattr(snapshot, "collect", lambda: {"records_visible": True, "available": True, "acceptance": {
        "current_streak": 1, "required_consecutive_passes": 5, "accepted": False,
        "sessions": [{"session_date": "2026-11-18", "classification": "PASS"}]}})
    a = PR._acceptance()
    assert a["status"] == "NOT MET" and a["streak"] == 1 and a["required"] == 5
    b = PR._next_blocker(a, {"status": "MET"}, {"all_set": True, "groups": []}, {"status": "NOT GIVEN"},
                         {"status": "NONE"})
    assert [x["id"] for x in b] == ["M1", "S5/S6", "EX14"] and "1 of 5" in b[0]["blocker"]


def test_settings_moved_not_changed():
    from trading.execution_lab import paper_test_settings as P
    from trading.paper_adapter import session as S
    assert S.APPROVED_SETTINGS is P.APPROVED_SETTINGS
    assert P.APPROVED_SETTINGS.symbol == "SPY"


@pytest.mark.parametrize("rel", ["trading/dashboard/paper_readiness.py", "trading/execution_lab/order_path.py",
                                 "trading/execution_lab/paper_test_settings.py"])
def test_panel_code_imports_no_order_path(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert "paper_adapter" not in text and "alpaca_client" not in text
