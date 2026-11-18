"""Item 17: the owner's recorded paper-test choices are in code, and they permit nothing by themselves.

Offline only: synthetic authorization files, the simulated paper API, no network. Values are compared with the owner's
records in docs/PAPER_TEST_DECISION_SHEET.md, never chosen here.
"""

from __future__ import annotations

from trading.execution_lab.policy import APPROVED, UNSET
from trading.execution_lab.session_limits import APPROVED_LIMITS
from trading.paper_adapter import session as S
from trading.execution_lab import ledger as L
from trading.paper_adapter.simulated import FakeBroker, SimulatedPaperTransport

from tests import test_paper_session as T
from tests.test_paper_session import no_network, writes_enabled  # noqa: F401  (fixtures)

# The owner's records, field by field (docs/PAPER_TEST_DECISION_SHEET.md, "Owner choices recorded so far").
RECORDED_POLICY = {
    "order_type": "limit", "time_in_force": "day", "protection_method": "stop_after_fill",          # group 3
    "max_unprotected_seconds": 60, "unprotected_exceeded_action": "block_and_alert",               # group 3
    "unknown_escalation_seconds": 120, "cancel_confirm_timeout_seconds": 60,                       # group 3
    "emergency_exposure_action": "leave_for_owner",                                                # group 3
    "max_orders_per_session": 2,                                                                   # group 4
    "max_shares_per_order": 1, "max_notional_per_order": 1000.0,                                   # group 1
}
RECORDED_LIMITS = {"max_position_shares": 1, "max_open_orders": 1, "max_gross_notional": 1000.0,   # group 1
                   "test_loss_limit": 5.0,                                                         # group 2
                   "max_cleanup_orders": 3, "max_cancel_requests": 3}                              # group 4
RECORDED_SETTINGS = {"symbol": "SPY",                                                              # group 1
                     "limit_price_bound_pct": 0.10, "resting_offset_pct": 5.0, "fill_wait_seconds": 10.0,  # script
                     "stop_distance_pct": 1.0,                                                     # group 3
                     "entry_cutoff_et": "11:15",                                                   # group 5
                     "max_quote_age_seconds": 5.0}                                                 # 2026-11-13 02:46 UTC


def test_code_holds_exactly_the_recorded_values():
    assert {k: getattr(APPROVED, k) for k in RECORDED_POLICY} == RECORDED_POLICY
    assert {k: getattr(APPROVED_LIMITS, k) for k in RECORDED_LIMITS} == RECORDED_LIMITS
    assert {k: getattr(S.APPROVED_SETTINGS, k) for k in RECORDED_SETTINGS} == RECORDED_SETTINGS
    assert S.APPROVED_SESSION_LIMITS is APPROVED_LIMITS
    assert not APPROVED.missing("entry") and not APPROVED.invalid() and not APPROVED_LIMITS.invalid()
    # The synthetic values the offline tests already exercise are the same numbers (only the symbol and label differ).
    assert {k: getattr(T.POLICY, k) for k in RECORDED_POLICY} == RECORDED_POLICY
    assert {k: getattr(T.LIMITS, k) for k in RECORDED_LIMITS} == RECORDED_LIMITS


def test_simulations_that_pass_no_policy_still_block():
    assert all(getattr(UNSET, f) is None for f in RECORDED_POLICY)
    from trading.execution_lab.lab import Lab
    import inspect
    assert inspect.signature(Lab).parameters["policy"].default is UNSET


def test_recorded_values_alone_permit_no_write(tmp_path, monkeypatch):
    """Approved values in code, but no written authorization and no flags: every write refused, nothing sent."""
    monkeypatch.delenv("ORDER_SUBMISSION_ENABLED", raising=False)
    tr = SimulatedPaperTransport(FakeBroker())
    s = S.SupervisedPaperSession(tr, L.Ledger(), now_fn=lambda: T.T0, intended=(T.REF, "synthetic"),
                                 kill_reader=T.Switch(), acceptance_reader=lambda: (True, "synthetic"),
                                 auth_path=tmp_path / "none.json", plan_path=tmp_path / "none.md",
                                 dryrun_evidence=T.clean_dryrun())
    reasons = " | ".join(s.write_reasons())
    assert "ORDER GUARD REFUSED" in reasons and "NO WRITTEN AUTHORIZATION" in reasons
    assert "POLICY UNSET" not in reasons and "SESSION LIMIT UNSET" not in reasons and "TEST SETTING UNSET" not in reasons
    assert s.run()["status"].startswith("NOT STARTED") and T.writes(tr) == []


def test_flags_without_authorization_still_refuse(tmp_path, writes_enabled):
    tr = SimulatedPaperTransport(FakeBroker())
    s = S.SupervisedPaperSession(tr, L.Ledger(), now_fn=lambda: T.T0, intended=(T.REF, "synthetic"),
                                 kill_reader=T.Switch(), acceptance_reader=lambda: (True, "synthetic"),
                                 auth_path=tmp_path / "none.json", plan_path=tmp_path / "none.md",
                                 dryrun_evidence=T.clean_dryrun())
    assert any("NO WRITTEN AUTHORIZATION" in r for r in s.write_reasons())
    assert s.run()["status"].startswith("NOT STARTED") and T.writes(tr) == []


def _auth(tmp_path, **over):
    plan = tmp_path / "plan.md"
    plan.write_text("synthetic plan v1", encoding="utf-8")
    return T.write_auth(tmp_path, plan, symbol="SPY", **over), plan


def test_an_authorization_that_differs_from_the_recorded_values_is_refused(tmp_path):
    auth_path, _ = _auth(tmp_path, stop_distance_pct=2.0, max_quote_age_seconds=10.0, entry_cutoff_et="11:25")
    import json
    auth = json.loads(auth_path.read_text(encoding="utf-8"))
    r = " | ".join(S.settings_reasons(APPROVED, APPROVED_LIMITS, S.APPROVED_SETTINGS, auth))
    for f in ("stop_distance_pct", "max_quote_age_seconds", "entry_cutoff_et"):
        assert f"AUTHORIZATION MISMATCH: {f}" in r, f


def test_a_matching_synthetic_authorization_has_no_settings_reasons(tmp_path):
    auth_path, _ = _auth(tmp_path)
    import json
    auth = json.loads(auth_path.read_text(encoding="utf-8"))
    assert S.settings_reasons(APPROVED, APPROVED_LIMITS, S.APPROVED_SETTINGS, auth) == []


def test_the_recorded_values_run_the_simulated_script_and_enforce_the_stop_from_the_fill(tmp_path, writes_enabled):
    """Simulated paper API only. The recorded values drive the session; the stop is 1% below the average fill."""
    s, tr, b, w, _ = T.make(tmp_path, policy=APPROVED, limits=APPROVED_LIMITS, settings=S.APPROVED_SETTINGS,
                            auth_over={"symbol": "SPY"})
    rep = s.run()
    assert rep["status"].startswith("COMPLETE (mechanics only)"), rep
    stops = [r["body"] for r in T.writes(tr) if r["method"] == "POST" and r["body"]["type"] == "stop"]
    assert [x["stop_price"] for x in stops] == ["99.00"]            # fill 100.01 x (1 - 1%) rounded down
    assert all(r["body"]["symbol"] == "SPY" and r["body"]["qty"] == "1" for r in T.writes(tr) if r["method"] == "POST")


# ------------------------------------------------- recorded values + order flags set: a bad authorization still refuses
import pytest  # noqa: E402

APPROVED_KW = dict(policy=APPROVED, limits=APPROVED_LIMITS, settings=S.APPROVED_SETTINGS)


@pytest.mark.parametrize("over, reason", [
    ({"expires_utc": "2030-06-03T14:30:00Z"}, "AUTHORIZATION EXPIRED"),                  # expired before T0 (14:45 UTC)
    ({"session_date": "2030-06-04"}, "NOT THE AUTHORIZED DAY"),
    ({"window_et": "11:00-11:30"}, "OUTSIDE THE AUTHORIZED WINDOW"),
    ({"stop_distance_pct": 2.0}, "AUTHORIZATION MISMATCH: stop_distance_pct"),
    ({"max_quote_age_seconds": 10.0}, "AUTHORIZATION MISMATCH: max_quote_age_seconds"),
    ({"entry_cutoff_et": "11:25"}, "AUTHORIZATION MISMATCH: entry_cutoff_et"),
    ({"symbol": "SYN"}, "AUTHORIZATION MISMATCH: symbol"),                                 # the recorded symbol is SPY
    ({"test_loss_limit": 50.0}, "AUTHORIZATION MISMATCH: test_loss_limit"),
])
def test_flags_set_but_a_bad_authorization_sends_nothing(tmp_path, writes_enabled, over, reason):
    s, tr, *_ = T.make(tmp_path, auth_over={"symbol": "SPY", **over}, **APPROVED_KW)
    assert any(reason in r for r in s.write_reasons()), s.write_reasons()
    assert s.run()["status"].startswith("NOT STARTED") and T.writes(tr) == []
