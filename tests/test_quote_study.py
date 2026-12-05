"""Quote study tool: SYNTHETIC quotes only (not market data). No network; a fake HTTP stands in for Alpaca."""

import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from trading import quote_study as S
from trading.alpaca_client import ReadOnlyAlpacaClient
from trading.execution_feasibility import CountingHttp

D = "2026-12-07"
T = S.at(D, "10:30")                                         # 15:30:00 UTC


def z(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def q(sec, bid=600.00, ask=600.01, bs=100, as_=100):
    """A synthetic quote record stamped `sec` seconds after T (negative = before)."""
    return {"t": z(T + timedelta(seconds=sec)), "bp": bid, "ap": ask, "bs": bs, "as": as_, "x": "V", "c": ["R"]}


# ---------------------------------------------------------------- point-in-time selection and validation

def test_newest_at_or_before_T_is_used():
    r = S.point_in_time([q(-8, ask=600.05), q(-3), q(4, ask=600.20)], T, complete=True)
    assert r["usable"] and r["cents"] == pytest.approx(1.0) and r["age_s"] == pytest.approx(3.0)


@pytest.mark.parametrize("bad, reason", [
    (dict(ask=600.00), "LOCKED"),
    (dict(ask=599.99), "CROSSED"),
    (dict(bs=0), "INCOMPLETE QUOTE"),
    (dict(ask=None), "INCOMPLETE QUOTE"),
])
def test_newer_invalid_quote_is_never_replaced_by_an_older_valid_one(bad, reason):
    r = S.point_in_time([q(-4), q(-1, **bad), q(2)], T, complete=True)
    assert not r["usable"] and r["reason"] == reason


def test_quote_just_after_T_is_ignored():
    r = S.point_in_time([q(-2), q(0.000001, ask=599.0)], T, complete=True)
    assert r["usable"] and r["cents"] == pytest.approx(1.0)


def test_quote_exactly_at_T_is_used():
    r = S.point_in_time([q(-2, ask=600.05), q(0)], T, complete=True)
    assert r["usable"] and r["age_s"] == 0 and r["cents"] == pytest.approx(1.0)


def test_exact_five_second_boundary():
    assert S.point_in_time([q(-5.0)], T, complete=True)["usable"]
    r = S.point_in_time([q(-5.001)], T, complete=True)
    assert not r["usable"] and r["reason"] == "STALE (> 5 s)" and r["age_s"] == pytest.approx(5.001)


def test_equal_stamps_take_the_last_one_returned():
    assert S.point_in_time([q(-1), q(-1, ask=600.00)], T, complete=True)["reason"] == "LOCKED"
    assert S.point_in_time([q(-1, ask=600.00), q(-1)], T, complete=True)["usable"]


def test_no_record_at_or_before_T():
    assert S.point_in_time([q(1), q(3)], T, complete=True)["reason"] == "NO RECORD AT OR BEFORE T"
    assert S.point_in_time([], T, complete=True)["reason"] == "NO RECORD AT OR BEFORE T"


def test_unreadable_timestamp_on_the_newest_record():
    bad = {**q(-1), "t": "not a time"}
    r = S.point_in_time([q(-3), bad, q(2)], T, complete=True)
    assert not r["usable"] and r["reason"] == "TIMESTAMP INVALID"


def test_out_of_order_records_are_not_trusted():
    r = S.point_in_time([q(-1), q(-3), q(2)], T, complete=True)
    assert r["reason"] == "TIMESTAMP INVALID"


# ---------------------------------------------------------------- coverage through T

def test_coverage_requires_finished_pagination_or_a_record_after_T():
    before_only = [q(-6), q(-2)]
    assert S.point_in_time(before_only, T, complete=False)["reason"] == "INCOMPLETE (coverage)"
    assert S.point_in_time(before_only, T, complete=True)["usable"]
    assert S.point_in_time(before_only + [q(0.5)], T, complete=False)["usable"]   # a record after T was seen


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, json.dumps(body)

    def json(self):
        return self._body


class FakeHttp:
    """Answers GET /v2/stocks/quotes from `responder(params) -> (status, body)`; records every call."""

    def __init__(self, responder):
        self.responder, self.calls = responder, []

    def get(self, url, headers, params, timeout):
        assert url == "https://data.alpaca.markets/v2/stocks/quotes"
        self.calls.append(dict(params))
        return FakeResponse(*self.responder(params))


def _client(responder, cap=70):
    http = CountingHttp(FakeHttp(responder), cap=cap, gap=0)
    return ReadOnlyAlpacaClient("SYNTHETIC", "SYNTHETIC", http=http, sleep=lambda s: None), http


def test_pagination_stopping_before_T_marks_the_snapshot_incomplete():
    # every page holds only records before T and offers another page: 5 pages, then the page cap stops it
    calls = iter(range(100))
    client, http = _client(lambda p: (200, {"quotes": {"SPY": [q(-9 + next(calls))]}, "next_page_token": "more"}))
    r = client.get_quotes("SPY", z(T - timedelta(seconds=10)), z(T + timedelta(seconds=50)), feed="iex",
                          max_pages=S.PAGES_PER_CELL)
    assert (r["pages"], r["complete"], http.count) == (5, False, 5)
    assert S.point_in_time(r["quotes"], T, r["complete"])["reason"] == "INCOMPLETE (coverage)"
    assert S.time_weighted(r["quotes"], T, r["complete"]) == {"reported": False, "reason": "INCOMPLETE (page cap)"}


# ---------------------------------------------------------------- time-weighted (separate metric)

def test_time_weighted_counts_valid_time_only():
    recs = [q(-2), q(25, ask=600.03), q(40, ask=600.00), q(45)]     # 1c for 25 s, 3c for 15 s, locked 5 s, 1c 5 s
    r = S.time_weighted(recs, T, complete=True)
    bp1, bp3 = S._spread(600, 600.01)["bp"], S._spread(600, 600.03)["bp"]
    assert r["valid_share"] == pytest.approx(45 / 50)
    assert r["mean_bp"] == pytest.approx((30 * bp1 + 15 * bp3) / 45)


# ---------------------------------------------------------------- collection (fake HTTP, caps)

def _window_responder(status=200):
    def responder(p):
        if status != 200:
            return status, {"message": "synthetic refusal"}
        t0 = datetime.fromisoformat(p["start"].replace("Z", "+00:00")) + timedelta(seconds=S.BEFORE_S)   # = T
        recs = [{"t": z(t0 + timedelta(seconds=s)), "bp": 600.0, "ap": 600.01 if p["feed"] == "sip" else 600.02,
                 "bs": 100, "as": 100} for s in (-3, 20)]
        return 200, {"quotes": {"SPY": recs}, "next_page_token": None}
    return responder


def test_collect_one_session(tmp_path):
    client, http = _client(_window_responder())
    res = S.collect(D, client, http, out_root=tmp_path)
    assert res["http_requests"] == 14 and res["stop_reason"] is None and len(res["cells"]) == 14
    assert {c["pit"]["usable"] for c in res["cells"].values()} == {True}
    assert res["cells"]["10:30 iex"]["pit"]["cents"] == pytest.approx(2.0)
    assert res["label"].startswith("QUOTE OBSERVATION") and "latency is not measured" in res["label"]
    folder = tmp_path / f"quote_study_{D}"
    assert (folder / "result.json").is_file() and (folder / "request_log.json").is_file()
    assert len(list(folder.glob("quotes_*.json.gz"))) == 14
    assert {c["feed"] for c in http.inner.calls} == {"sip", "iex"}
    assert "APCA" not in (folder / "request_log.json").read_text()


def test_session_cap_stops_requests_and_labels_the_rest(tmp_path):
    client, http = _client(_window_responder(), cap=3)
    res = S.collect(D, client, http, out_root=tmp_path)
    reasons = [c["pit"].get("reason") for c in res["cells"].values()]
    assert res["http_requests"] == 3 and res["stop_reason"] == "request cap"
    assert reasons[:3] == [None] * 3 and set(reasons[3:]) == {"NOT REQUESTED (cap)"}


def test_cap_reached_mid_cell_is_incomplete_coverage(tmp_path):
    paging = lambda p: (200, {"quotes": {"SPY": []}, "next_page_token": "more"})
    client, http = _client(paging, cap=2)
    res = S.collect(D, client, http, out_root=tmp_path)
    assert res["cells"]["09:45 sip"]["pit"]["reason"] == "INCOMPLETE (coverage)"
    assert res["cells"]["09:45 iex"]["pit"]["reason"] == "NOT REQUESTED (cap)"


def test_refusal_is_recorded_not_retried(tmp_path):
    client, http = _client(_window_responder(status=403))
    res = S.collect(D, client, http, out_root=tmp_path)
    assert {c["pit"]["reason"] for c in res["cells"].values()} == {"REFUSED (HTTP 403)"}
    assert http.count == 14                                       # one request per cell, no retry of a 403


def _study_bytes(root):
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file())


def test_reduced_storage_cap_stops_and_everything_stays_within_it(tmp_path, monkeypatch):
    (tmp_path / "quote_study_2026-12-04").mkdir()
    (tmp_path / "quote_study_2026-12-04" / "request_log.json").write_bytes(b"x" * 500)   # an earlier session's bytes
    monkeypatch.setattr(S, "MAX_BYTES", 500 + S.COMPLETION_RESERVE + 450)        # room for about two quote files
    client, http = _client(_window_responder())
    res = S.collect(D, client, http, out_root=tmp_path)
    stored = [k for k, c in res["cells"].items() if "file" in c]
    assert res["stop_reason"] == "storage cap" and 1 <= len(stored) < 14
    assert res["cells"][list(res["cells"])[len(stored)]]["pit"]["reason"] == "NOT STORED (storage cap)"
    assert http.count == len(stored) + 1                          # the next request is not sent after the stop
    assert res["result_stored"] and res["log_stored"] and res["session_complete"] is False
    on_disk = json.loads((tmp_path / f"quote_study_{D}" / "result.json").read_text())
    assert on_disk["session_complete"] is False and on_disk["stop_reason"] == "storage cap"
    assert _study_bytes(tmp_path) <= S.MAX_BYTES


def test_completion_record_that_cannot_fit_is_not_written(tmp_path, monkeypatch):
    (tmp_path / "quote_study_2026-12-04").mkdir()
    (tmp_path / "quote_study_2026-12-04" / "request_log.json").write_bytes(b"x" * 990)
    monkeypatch.setattr(S, "MAX_BYTES", 1000)
    client, http = _client(_window_responder())
    res = S.collect(D, client, http, out_root=tmp_path)
    assert res["stop_reason"] == "storage cap" and http.count == 1
    assert res["result_stored"] is False and res["session_complete"] is False
    assert not (tmp_path / f"quote_study_{D}" / "result.json").exists()
    assert _study_bytes(tmp_path) <= 1000
    assert S.used_so_far(tmp_path) >= S.SESSION_CAP               # an unrecorded folder counts as a full session


def test_log_is_dropped_before_the_result_when_only_the_result_fits(tmp_path, monkeypatch):
    client, http = _client(_window_responder(status=403))         # no quote files; result + log only
    probe = S.collect(D, *_client(_window_responder(status=403)), out_root=tmp_path / "probe")
    folder = tmp_path / "probe" / f"quote_study_{D}"
    result_size = (folder / "result.json").stat().st_size
    monkeypatch.setattr(S, "MAX_BYTES", result_size + 50)         # the request log (well over 50 bytes) cannot fit
    res = S.collect(D, client, http, out_root=tmp_path / "real")
    assert probe["log_stored"] and res["result_stored"] and res["log_stored"] is False
    assert res["session_complete"] is False
    assert not (tmp_path / "real" / f"quote_study_{D}" / "request_log.json").exists()
    assert _study_bytes(tmp_path / "real") <= S.MAX_BYTES


def test_completion_reserve_bounds_the_worst_case_record_and_log(tmp_path):
    long = "9" * 5000
    worst = lambda p: (200, {"quotes": {"SPY": [{"t": "2026-12-07T15:29:59." + long + "Z", "bp": 1, "ap": 2,
                                                  "bs": 1, "as": 1}]}, "next_page_token": None})
    client, http = _client(worst, cap=S.SESSION_CAP)
    res = S.collect(D, client, http, out_root=tmp_path)
    for _ in range(S.SESSION_CAP - len(http.log)):               # pad the log to the session cap's 70 entries
        http.log.append(dict(http.log[-1]))
    size = len(S._encode(http.log)) + len(S._encode(res))
    assert len(http.log) == S.SESSION_CAP and size < S.COMPLETION_RESERVE / 2
    assert max(len(c["pit"].get("stamp") or "") for c in res["cells"].values()) == S.MAX_STAMP_CHARS


def test_study_cap_counts_prior_sessions_and_crashed_runs(tmp_path):
    (tmp_path / "quote_study_2026-12-07").mkdir()
    (tmp_path / "quote_study_2026-12-07" / "result.json").write_text(json.dumps({"http_requests": 14}))
    (tmp_path / "quote_study_2026-12-08").mkdir()                 # crashed: no result.json
    assert S.used_so_far(tmp_path) == 14 + S.SESSION_CAP


# ---------------------------------------------------------------- gates (nothing sent when refused)

def _repo(tmp_path, approval=True, commit=True):
    plan = tmp_path / S.PLAN_REL
    plan.parent.mkdir(parents=True)
    plan.write_text("synthetic plan\n")
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path,
                                    capture_output=True, check=True)
    git("init", "-q")
    if commit:
        git("add", S.PLAN_REL)
        git("commit", "-q", "-m", "plan")
    appr = tmp_path / "approval.json"
    if approval:
        appr.write_text(json.dumps({"decision": "Q3", "approved": True, "approved_by": "owner"}))
    return tmp_path, appr


AFTER = S.at(D, "16:20")


def test_gates_pass_with_everything_in_place(tmp_path):
    root, appr = _repo(tmp_path)
    g = S.gates(D, AFTER, root=root, approval=appr)
    assert g["plan"] == S.PLAN_REL and len(g["plan_sha256"]) == 64


@pytest.mark.parametrize("case, match", [
    ("unlisted", "not one of the 10"),
    ("early", "too early"),
    ("collected", "already collected"),
    ("no_approval", "no owner approval"),
    ("wrong_decision", "does not record decision Q3"),
    ("uncommitted", "not committed"),
    ("changed", "uncommitted changes"),
])
def test_gates_refuse(tmp_path, case, match):
    root, appr = _repo(tmp_path, approval=case != "no_approval", commit=case != "uncommitted")
    d, now = D, AFTER
    if case == "unlisted":
        d = "2026-12-21"
    if case == "early":
        now = AFTER - timedelta(seconds=1)
    if case == "collected":
        (root / "data" / "feasibility" / f"quote_study_{D}").mkdir(parents=True)
    if case == "wrong_decision":
        appr.write_text(json.dumps({"decision": "Q2", "approved": True}))
    if case == "changed":
        (root / S.PLAN_REL).write_text("edited\n")
    with pytest.raises(S.Refused, match=match):
        S.gates(d, now, root=root, approval=appr)


def test_cli_refuses_without_sending(capsys):
    assert S.main(["collect", "--date", "2026-12-01"]) == S.EXIT_REFUSED
    assert "No request sent" in capsys.readouterr().out


def test_fixed_sessions_are_full_xnys_days_after_the_reserved_end():
    from trading.sessions import sessions_between
    from datetime import date
    days = {s.date.isoformat(): s for s in sessions_between(date(2026, 12, 7), date(2026, 12, 18))}
    assert tuple(sorted(days)) == S.DATES and not any(s.early_close for s in days.values())


# ---------------------------------------------------------------- summary (offline)

def _session(cents_sip, cents_iex, tw=True):
    cells = {}
    for hhmm in S.TIMES:
        for feed, c in (("sip", cents_sip), ("iex", cents_iex)):
            pit = ({"usable": True, "bid": 600.0, "ask": 600.0 + c / 100, **S._spread(600.0, 600.0 + c / 100)}
                   if c is not None else {"usable": False, "reason": "STALE (> 5 s)"})
            cells[f"{hhmm} {feed}"] = {"pit": pit, "tw": {"reported": tw, "valid_share": 1.0,
                                                          "mean_bp": 0.2 if tw else None}}
    return {"cells": cells}


def test_summary_percentiles_insufficient_and_matched_pairs(tmp_path):
    for i, d in enumerate(S.DATES):
        if i == 9:
            continue                                              # one session never run
        sip = 1 if i < 8 else None                                # session 9: SIP stale everywhere
        (tmp_path / f"quote_study_{d}").mkdir()
        (tmp_path / f"quote_study_{d}" / "result.json").write_text(json.dumps(_session(sip, 2)))
    r = S.summary(tmp_path)
    assert r["sessions_collected"] == 9 and r["label"].startswith("QUOTE OBSERVATION")
    sip, iex = r["feeds"]["sip"], r["feeds"]["iex"]
    assert sip["usable"] == 56 and sip["scheduled"] == 70
    assert sip["unusable_counts"] == {"STALE (> 5 s)": 7, "NOT RUN": 7}
    assert sip["per_time"]["10:30"] == {"n": 8, "of": 10, "median_cents": 1.0, "max_cents": 1.0,
                                        "median_bp": pytest.approx(S._spread(600, 600.01)["bp"]),
                                        "max_bp": pytest.approx(S._spread(600, 600.01)["bp"])}
    assert sip["grid_point_in_time_cents"]["10:30"][S.DATES[8]] == "STALE (> 5 s)"
    assert iex["usable"] == 63 and iex["pooled_percentiles"]["p95_cents"] == pytest.approx(2.0)
    assert "p99_cents" not in iex["pooled_percentiles"]
    pairs = r["iex_vs_sip_as_returned_by_alpaca"]
    assert pairs["complete_matched_pairs"] == 56 and pairs["median_diff_cents"] == pytest.approx(1.0)
    assert pairs["share_same_bid_and_ask"] == 0
    assert r["time_weighted_separate"]["cells"]["10:30 sip"]["n"] == 9
    assert "3-16 minute" in r["time_weighted_separate"]["note"]


def test_summary_insufficient_below_eight(tmp_path):
    for d in S.DATES[:7]:
        (tmp_path / f"quote_study_{d}").mkdir()
        (tmp_path / f"quote_study_{d}" / "result.json").write_text(json.dumps(_session(1, 1)))
    assert S.summary(tmp_path)["feeds"]["sip"]["per_time"]["12:00"] == {"n": 7, "of": 10,
                                                                         "result": "INSUFFICIENT (7 of 10)"}


def test_nearest_rank():
    assert S.nearest_rank([5, 1, 3, 2, 4], 50) == 3 and S.nearest_rank([1, 2], 95) == 2
    assert S.nearest_rank([], 50) is None


# ---------------------------------------------------------------- same verdict as the paper adapter

@pytest.mark.parametrize("rec", [
    q(-1), q(-5.0), q(-5.001), q(-1, ask=600.00), q(-1, ask=599.99), q(-1, bs=0), q(-1, as_=-1), q(-1, bid=None),
    q(-1, ask="600.01"), q(-1, bs=True), {**q(-1), "t": "not a time"}, {**q(-1), "t": "2026-12-07T15:29:59"},
    {**q(-1), "t": "2026-12-07T10:29:59.123456789-05:00"}, q(0),
])
def test_price_and_size_validation_agrees_with_the_paper_adapter(rec):
    from trading.paper_adapter import quotes as QT              # the adapter's own checks, imported by the test only
    quote, reasons = QT.parse("SPY", rec)
    reasons = reasons or QT.check(quote, "SPY", T, S.MAX_AGE_S)
    prices, reason = S.validate(rec, S.secs(T))
    assert (prices is None) == bool(reasons), (reasons, reason)
    if prices:
        assert (prices["bid"], prices["ask"]) == (quote.bid, quote.ask)
    else:
        word = reason.split(" (")[0].replace("INCOMPLETE QUOTE", "INCOMPLETE").replace("TIMESTAMP INVALID", "TIMESTAMP")
        assert any(word in x for x in reasons), (reasons, reason)


# ---------------------------------------------------------------- full timestamp precision (regressions)

def ns(nanos, base="2026-12-07T15:30:00"):
    """A stamp `nanos` nanoseconds after base (base = T); Alpaca sends up to nine fractional digits."""
    sec, frac = divmod(nanos, 10 ** 9)
    whole = datetime.fromisoformat(base + "+00:00") + timedelta(seconds=sec)
    return whole.strftime("%Y-%m-%dT%H:%M:%S") + f".{frac:09d}Z"


def test_one_nanosecond_after_T_is_excluded():
    late = {**q(0, ask=599.0), "t": ns(1)}                        # crossed, 1 ns after T: must not be selected
    r = S.point_in_time([q(-2), late], T, complete=True)
    assert r["usable"] and r["cents"] == pytest.approx(1.0)
    # and it proves coverage through T even when pagination did not finish
    assert S.point_in_time([q(-2), late], T, complete=False)["usable"]


def test_stamp_exactly_at_T_with_nine_digits_qualifies():
    r = S.point_in_time([q(-2, ask=600.05), {**q(0), "t": ns(0)}], T, complete=True)
    assert r["usable"] and r["age_s"] == 0 and r["cents"] == pytest.approx(1.0)


def test_age_boundary_at_nanosecond_precision():
    assert S.point_in_time([{**q(0), "t": ns(-5 * 10 ** 9)}], T, complete=True)["usable"]
    r = S.point_in_time([{**q(0), "t": ns(-5 * 10 ** 9 - 1)}], T, complete=True)
    assert r["reason"] == "STALE (> 5 s)"


def test_ordering_uses_nanoseconds():
    a, b = {**q(0), "t": ns(-1000)}, {**q(0, ask=600.00), "t": ns(-999)}   # differ only in the 7th-9th digits
    assert S.point_in_time([a, b], T, complete=True)["reason"] == "LOCKED"     # b is newer: it is the candidate
    assert S.point_in_time([b, a], T, complete=True)["reason"] == "TIMESTAMP INVALID"   # out of order


def test_more_than_nine_digits_and_offsets_keep_full_precision():
    assert S.stamp_s("2026-12-07T15:30:00.0000000001Z") > S.secs(T)
    assert S.stamp_s("2026-12-07T10:30:00.000000000-05:00") == S.secs(T)


def test_time_weighted_record_in_force_is_judged_on_structure_not_age():
    r = S.time_weighted([q(-9), q(30, ask=600.03)], T, complete=True)   # 9 s old at T: still in force until +30 s
    assert r["valid_share"] == pytest.approx(1.0)
