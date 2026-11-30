"""SYNTHETIC: the additions to the approved Stage A prototype. (1) No fetch without Decision 2. (2) Every UNDETERMINED
verdict states why, listing exactly what is missing. Fake data only; never evidence of market behaviour."""

import hashlib
import json
from pathlib import Path

import pytest

from tests.test_sector_stage_a import FakeData, _synthetic_decision_2, run_a1, run_a2  # noqa: F401 (autouse fixture)
from trading import sector_stage_a as A

ROOT = Path(__file__).resolve().parents[1]
CAND = ROOT / "research" / "candidates" / "sector_relative_strength"
LAST = (A.DATES[5], "X", "XLY")


def test_approved_preregistration_is_in_the_project_unchanged_and_candidate_stays_proposed():
    pre = (CAND / "STAGE_A_PREREGISTRATION.md").read_bytes()
    assert hashlib.sha256(pre).hexdigest() == "f680b0da1fa64303c198a9e8eb5cfa6876db247c9b44014e60e1c573098dff14"
    assert json.loads((CAND / "STATUS.json").read_text(encoding="utf-8"))["state"] == "PROPOSED"


@pytest.mark.parametrize("content", [None, "not json", json.dumps({"decision": 2, "approved": "yes"}),
                                     json.dumps({"decision": 1, "approved": True}), json.dumps([2, True])])
def test_no_fetch_without_decision_2_and_no_request_is_made(tmp_path, monkeypatch, content):
    p = tmp_path / "DECISION_2_APPROVAL.json"
    if content is not None:
        p.write_text(content)
    monkeypatch.setattr(A, "DECISION_2_PATH", p)
    data = FakeData()
    with pytest.raises(A.Refused, match="Decision 2"):
        run_a1(tmp_path, data)
    with pytest.raises(A.Refused, match="Decision 2"):
        run_a2(tmp_path, data)
    assert data.urls == []                                    # refused before any request


def _undetermined_lines_all_have_reasons(text):
    lines = [ln for ln in text.splitlines() if "UNDETERMINED" in ln]
    assert lines
    for ln in lines:
        assert "UNDETERMINED: " in ln or "UNDETERMINED (incomplete run): " in ln, ln


def test_access_failure_report_names_the_exact_untried_window(tmp_path):
    res, gate, _ = run_a1(tmp_path / "a", FakeData(quote_status=(LAST, 403)))
    _, agr, _, _ = run_a2(tmp_path / "b", FakeData())
    text = A.report(gate, agr)
    _undetermined_lines_all_have_reasons(text)
    xly = next(ln for ln in text.splitlines() if ln.strip().startswith("XLY"))
    assert "UNDETERMINED (incomplete run): " in xly
    assert "1 scheduled window untried (2021-04-23 X XLY, access failure)" in xly
    assert "quotes path stopped after an access failure (HTTP 403 at 2021-04-23 X XLY)" in xly
    xlb = next(ln for ln in text.splitlines() if ln.strip().startswith("XLB"))
    assert "untried" not in xlb and "quotes path stopped" in xlb            # XLB is complete; the run is not
    assert "Feed-rank agreement (A2, SIP vs IEX leader): NOT CONTRADICTED" in text


def test_logs_not_stored_is_the_stated_reason(tmp_path):
    ref, _, _ = run_a1(tmp_path / "ref", FakeData())
    cap = ref["bytes_total_before_logs"] + (ref["bytes_total"] - ref["bytes_total_before_logs"]) // 2
    _, gate, _ = run_a1(tmp_path / "cap", FakeData(), max_bytes=cap, reserve_per_page=0, log_reserve=0)
    [why] = A.gate_reasons(gate)
    assert why.startswith("logs not stored (storage cap: logs (") and why.endswith(" would exceed {})".format(cap))
    assert all(A.gate_reasons(gate, s) == [why] for s in A.SYMBOLS)
    assert f"UNDETERMINED (incomplete run): {why}" in A.report(gate, {"verdict": "NOT CONTRADICTED", "run_complete": True,
                                                                     "measurable_dates": 6, "agreeing_dates": 6,
                                                                     "per_date": {}})


def test_request_cap_lists_every_untried_window_with_its_status(tmp_path):
    res, gate, http = run_a1(tmp_path, FakeData(), cap=50)
    untried = gate["completion"]["untried"]
    assert http.count == 50 and len(untried) == 108 - 50        # 50 windows fetched, then the cap stops the run
    [line] = [r for r in A.gate_reasons(gate) if "untried" in r]
    assert line.startswith(f"{len(untried)} scheduled windows untried (")
    for k in untried:                                         # every missing window is named, none summarised away
        assert f"{k}, {res['windows'][k]['status'].lower()}" in line
    assert any(r.startswith("run stopped: request cap") for r in A.gate_reasons(gate))


def test_insufficient_windows_names_the_unmeasured_windows(tmp_path):
    flat = lambda s, d, w: (100.0, 100.0) if s == "XLE" and d in A.DATES[:2] else None   # locked: no measurable spread
    _, gate, _ = run_a1(tmp_path, FakeData(quote_prices=flat))
    xle = gate["etfs"]["XLE"]
    assert gate["run_complete"] and xle["state"] == "INSUFFICIENT WINDOWS" and xle["windows_measured"] == 8
    [why] = A.gate_reasons(gate)
    assert why.startswith("XLE: 8 of 12 windows measured (minimum 10); not measured: ")
    assert why.count("fetched, no measurable spread") == 4 and "2016-03-28 E XLE" in why
    assert gate["verdict"] == "UNDETERMINED" and A.report(gate, {"verdict": "NOT CONTRADICTED", "run_complete": True,
                                                                "measurable_dates": 6, "agreeing_dates": 6,
                                                                "per_date": {}}).count("XLE: 8 of 12") == 1


def test_agreement_undetermined_states_which_dates_and_feeds_are_missing(tmp_path):
    _, agr, _, _ = run_a2(tmp_path / "iex", FakeData(iex_unavailable_years=(2016, 2017, 2018)))
    assert agr["verdict"] == "UNDETERMINED" and agr["run_complete"]
    why = A.agreement_reasons(agr)
    assert why[0] == "3 of 6 dates measurable (minimum 4)"
    assert "2016-03-28: sip 9 of 9 ETFs with 30 bars, iex UNAVAILABLE" in why[1]
    # incomplete run: the aggregate cap (4 requests) stops on the third date
    _, inc, _, _ = run_a2(tmp_path / "cap", FakeData(), cap=4)
    why = A.agreement_reasons(inc)
    assert any(r.startswith("run stopped: request cap") for r in why)
    assert any(r.startswith("4 dates not fully attempted (2018-06-07: sip STOPPED (request cap), iex NOT FETCHED; ") for r in why)


def test_clean_run_report_has_no_undetermined(tmp_path):
    _, gate, _ = run_a1(tmp_path / "a", FakeData())
    _, agr, _, _ = run_a2(tmp_path / "b", FakeData())
    text = A.report(gate, agr)
    assert "UNDETERMINED" not in text and "Cost gate (A1, S <= 3.0 bp, unrounded): NOT CONTRADICTED" in text
