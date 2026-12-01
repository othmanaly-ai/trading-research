"""SYNTHETIC: the one-collection command (Decision 2 review). No network, no credentials: every response comes from
FakeData, and the command is checked to make zero requests unless the owner's approval file exists."""

import json

import pytest

from tests.test_sector_stage_a import FakeData
from trading import sector_stage_a as A
from trading import spread_measurement as sm

APPROVED = {"decision": 2, "approved": True, "note": "SYNTHETIC test fixture"}


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Real approval path replaced by a tmp path that does NOT exist; outputs go to tmp; credentials and the network
    fail the test if anything reaches them."""
    monkeypatch.setattr(A, "DECISION_2_PATH", tmp_path / "DECISION_2_APPROVAL.json")
    monkeypatch.setattr(A, "OUT_ROOT", tmp_path / "feasibility")
    import requests
    import trading.alpaca_client as ac

    def boom(*a, **k):
        raise AssertionError("credentials or network reached")
    monkeypatch.setattr(ac, "load_credentials", boom)
    monkeypatch.setattr(requests, "Session", boom)
    return tmp_path


def approve(tmp_path, rec=APPROVED):
    (tmp_path / "DECISION_2_APPROVAL.json").write_text(json.dumps(rec))


def test_real_approval_file_does_not_exist_and_status_stays_proposed():
    assert not A.DECISION_2_PATH.exists()
    status = json.loads((sm.PROJECT_ROOT / "research/candidates/sector_relative_strength/STATUS.json").read_text("utf-8"))
    assert status["state"] == "PROPOSED"


def test_collect_without_approval_refuses_before_credentials_or_any_request(sandbox, capsys):
    assert A.main(["collect"]) == A.EXIT_REFUSED
    assert "REFUSED: Decision 2 (data download) not approved" in capsys.readouterr().out
    assert not (sandbox / "feasibility").exists()                 # no output folder created


def test_collect_function_itself_refuses_without_approval(sandbox):
    data = FakeData()
    with pytest.raises(A.Refused, match="Decision 2"):
        A.collect(sandbox / "out", data, "FAKE", "FAKE", gap=0)
    assert data.urls == []


def test_preflight_refuses_a_changed_preregistration_and_a_second_run(sandbox, monkeypatch):
    approve(sandbox)
    gate = A.preflight()                                          # the committed, approved pre-registration
    assert gate["plan_sha256"] == A.PREREG_SHA256
    monkeypatch.setattr(A, "PREREG_SHA256", "0" * 64)
    with pytest.raises(A.Refused, match="is not the approved"):
        A.preflight()
    monkeypatch.undo()
    monkeypatch.setattr(A, "DECISION_2_PATH", sandbox / "DECISION_2_APPROVAL.json")
    monkeypatch.setattr(A, "OUT_ROOT", sandbox / "feasibility")
    (sandbox / "feasibility" / "sector_stage_a_20270101T000000Z").mkdir(parents=True)
    with pytest.raises(A.Refused, match="runs once"):
        A.preflight()


def test_limits_are_624_requests_102_mb_and_zero_cost():
    assert (A.TOTAL_MAX_REQUESTS, A.TOTAL_MAX_BYTES, A.MAX_COST_USD) == (624, 102_000_000, 0)
    p = A.collection_plan()
    assert p["total"]["max_requests"] == 624 and p["total"]["max_bytes"] == 102_000_000 and p["dates"] == list(A.DATES)


def test_free_endpoints_only_refuses_anything_else_before_sending():
    data = FakeData()
    free = A.FreeEndpointsOnly(data)
    for url in ("https://paper-api.alpaca.markets/v2/account", "https://data.alpaca.markets/v1/corporate-actions",
                "https://data.alpaca.markets/v2/stocks/meta/conditions/quote", "https://api.alpaca.markets/v2/orders"):
        with pytest.raises(A.Refused, match="not sent"):
            free.get(url, headers={}, params={}, timeout=1)
    assert data.urls == []


def test_full_synthetic_collection_stays_inside_every_limit(sandbox):
    approve(sandbox)
    data = FakeData()
    f = A.collect(sandbox / "out", data, "FAKE", "FAKE", gap=0)
    assert f["http_requests"]["total"] == len(data.urls) == 108 + 12
    assert set(data.urls) <= set(A.FREE_ENDPOINTS)                # $0: only the free historical endpoints
    assert f["bytes_total"] <= A.TOTAL_MAX_BYTES
    a1 = json.loads((sandbox / "out/a1/fetch_result.json").read_text())
    a2 = json.loads((sandbox / "out/a2/fetch_result.json").read_text())
    assert a1["limits"]["max_bytes_actual_incl_logs"] + a2["limits"]["max_bytes_actual_incl_logs"] == A.TOTAL_MAX_BYTES
    assert a1["limits"]["aggregate_requests"] + a2["limits"]["aggregate_requests"] == A.TOTAL_MAX_REQUESTS
    report = (sandbox / "out/REPORT.txt").read_text()
    assert "Cost gate (A1, S <= 3.0 bp, unrounded): NOT CONTRADICTED" in report and "UNDETERMINED" not in report


def test_request_caps_stop_at_624_in_total_and_the_report_says_why(sandbox):
    approve(sandbox)
    data = FakeData(quote_pages=lambda s, d, w: 15, bar_pages=3)  # would need 1620 + 36 requests uncapped
    f = A.collect(sandbox / "out", data, "FAKE", "FAKE", gap=0)
    assert f["http_requests"] == {"A1": 600, "A2": 24, "total": 624, "cap": 624} and len(data.urls) == 624
    report = (sandbox / "out/REPORT.txt").read_text()
    assert "UNDETERMINED (incomplete run): run stopped: request cap: hard cap of 600 HTTP requests reached" in report


def test_findings_never_exceed_the_total_storage_cap(sandbox, monkeypatch):
    approve(sandbox)
    monkeypatch.setattr(A, "TOTAL_MAX_BYTES", 1)                  # nothing more may be written
    with pytest.raises(A.StorageCapReached):
        A.collect(sandbox / "out", FakeData(), "FAKE", "FAKE", gap=0)
    assert not (sandbox / "out/findings.json").exists() and not (sandbox / "out/REPORT.txt").exists()
