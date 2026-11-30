"""Fake-data tests of the Stage A limits (approved prototype tests, unchanged; SYNTHETIC data only, never evidence of
market behaviour). Fetches run only because each test grants a SYNTHETIC Decision 2 in its temporary folder.

Every response comes from FakeData below. No network, no credentials (the client gets the strings "FAKE"),
no project file written. Held-out dates are only ever passed to guards, which must refuse them before any request.
"""

import gzip
import json
from datetime import datetime, timedelta, timezone

import pytest

from trading import sector_stage_a as A
from trading.alpaca_client import DATA_URL, ReadOnlyAlpacaClient
from trading.execution_feasibility import ET, CountingHttp, et_utc


class FakeResp:
    def __init__(self, body, status=200):
        self.body, self.status_code, self.text = body, status, json.dumps(body)

    def json(self):
        return self.body


def ts(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class FakeData:
    """SYNTHETIC quotes and bars. spread_cents(sym, date, window_id) -> cents; pages(...) -> pages per window."""

    def __init__(self, spread_cents=lambda s, d, w: 2.0, quote_pages=lambda s, d, w: 1, gap=None, quote_status=None,
                 bar_pages=1, iex_unavailable_years=(), missing_bar=None, post_cutoff_bar=False, returns=None,
                 quote_prices=None, bar_429_first=False):
        self.spread_cents, self.quote_pages, self.gap = spread_cents, quote_pages, gap
        self.quote_status, self.bar_pages, self.iex_unavailable_years = quote_status, bar_pages, iex_unavailable_years
        self.missing_bar, self.post_cutoff_bar, self.returns = missing_bar, post_cutoff_bar, returns or {}
        self.quote_prices, self.bar_429_first, self._429_done = quote_prices, bar_429_first, set()
        self.urls, self.params = [], []

    def get(self, url, headers, params, timeout):
        assert url.startswith(DATA_URL), url                  # only the data host, only GET (no other method exists)
        assert headers["APCA-API-KEY-ID"] == "FAKE"
        self.urls.append(url)
        self.params.append(dict(params))
        start = datetime.fromisoformat(params["start"].replace("Z", "+00:00")).astimezone(ET)
        d = start.date().isoformat()
        page = int(params.get("page_token") or 0)
        if url.endswith("/v2/stocks/quotes"):
            return self._quotes(params, d, start, page)
        return self._bars(params, d, page)

    def _quotes(self, params, d, start, page):
        sym = params["symbols"]
        wid = "E" if start.hour == 10 else "X"
        if self.quote_status and self.quote_status[0] == (d, wid, sym):
            return FakeResp({"message": "SYNTHETIC refusal"}, self.quote_status[1])
        end = datetime.fromisoformat(params["end"].replace("Z", "+00:00")).astimezone(ET)
        n = self.quote_pages(sym, d, wid)
        c = self.spread_cents(sym, d, wid) / 100
        rows, t = [], start
        while t <= end:
            if not (self.gap and self.gap[0] == (d, wid, sym) and self.gap[1] <= (t - start).total_seconds() < self.gap[2]):
                px = self.quote_prices(sym, d, wid) if self.quote_prices else None
                b, a = px if px else (round(100 - c / 2, 4), round(100 + c / 2, 4))
                rows.append({"t": ts(t), "bp": b, "ap": a, "bs": 3, "as": 3,
                             "bx": "P", "ax": "P", "c": ["R"], "z": "B"})
            t += timedelta(seconds=1)
        chunk = max(1, len(rows) // n + 1)
        part = rows[page * chunk:(page + 1) * chunk]
        return FakeResp({"quotes": {sym: part}, "next_page_token": str(page + 1) if page + 1 < n else None})

    def _bars(self, params, d, page):
        feed, syms = params["feed"], params["symbols"].split(",")
        if self.bar_429_first and (d, feed) not in self._429_done:
            self._429_done.add((d, feed))
            return FakeResp({"message": "SYNTHETIC rate limit"}, 429)
        if feed == "iex" and int(d[:4]) in self.iex_unavailable_years:
            return FakeResp({"message": "SYNTHETIC: no IEX history"}, 403)
        open_ = datetime.fromisoformat(f"{d}T09:30:00").replace(tzinfo=ET)
        bars = {}
        for s in syms:
            r = self.returns.get((d, feed, s), self.returns.get((d, s), 0.001 * (A.SYMBOLS.index(s) + 1)))
            rows = []
            for i in range(30):
                if self.missing_bar == (d, feed, s, i):
                    continue
                rows.append({"t": ts(open_ + timedelta(minutes=i)), "o": 50.0, "h": 51, "l": 49,
                             "c": 50.0 * (1 + r) if i == 29 else 50.0, "v": 1000, "n": 10, "vw": 50.0})
            if self.post_cutoff_bar:
                rows.append({"t": ts(open_ + timedelta(minutes=30)), "o": 1, "h": 1, "l": 1, "c": 1, "v": 1, "n": 1, "vw": 1})
            bars[s] = rows
        n = self.bar_pages(d, feed) if callable(self.bar_pages) else self.bar_pages
        return FakeResp({"bars": bars if page == 0 else {}, "next_page_token": str(page + 1) if page + 1 < n else None})


@pytest.fixture(autouse=True)
def _synthetic_decision_2(tmp_path, monkeypatch):
    """The real Decision 2 is NOT approved; these synthetic fetches use a test-only approval in tmp_path."""
    p = tmp_path / "DECISION_2_APPROVAL_SYNTHETIC.json"
    p.write_text(json.dumps({"decision": 2, "approved": True, "note": "SYNTHETIC test fixture"}))
    monkeypatch.setattr(A, "DECISION_2_PATH", p)


def client(data, cap, per_cell=None):
    http = CountingHttp(data, cap=cap, gap=0)
    front = http if per_cell is None else A.PerCellCap(http, per_cell)
    return ReadOnlyAlpacaClient("FAKE", "FAKE", http=front, sleep=lambda s: None), http


def run_a1(tmp_path, data, cap=A.A1_MAX_REQUESTS, **kw):
    c, http = client(data, cap)
    out = tmp_path / "a1"
    res = A.fetch_quotes(c, http, out, **kw)
    return res, A.cost_gate(A.analyze_quotes(res, out), res), http


def run_a2(tmp_path, data, cap=A.A2_MAX_REQUESTS, per_cell=A.A2_MAX_REQUESTS_PER_CELL, **kw):
    c, http = client(data, cap, per_cell)
    out = tmp_path / "a2"
    res = A.fetch_signal_bars(c, http, out, **kw)
    return res, A.leader_agreement(res, out), http, out


# ------------------------------------------------ scope: 9 ETFs, 6 development dates, nothing held out

def test_only_the_six_development_dates_pass_and_holdout_is_refused_before_any_request(tmp_path):
    A.check_dates(A.DATES)
    data = FakeData()
    for bad in ("2016-03-29",                # another development date
                "2022-03-01", "2024-06-28",  # validation period
                "2024-07-01", "2026-10-30",  # final period
                "2019-11-29"):               # early close
        with pytest.raises(A.Refused):
            A.check_dates([bad])
        c, http = client(data, 600)
        with pytest.raises(A.Refused):
            A.fetch_quotes(c, http, tmp_path / bad, dates=[bad])
        c2, http2 = client(data, 24, per_cell=2)
        with pytest.raises(A.Refused):
            A.fetch_signal_bars(c2, http2, tmp_path / bad, dates=[bad])
    assert data.urls == []                   # no request was ever made for a refused date


def test_only_the_nine_etfs_pass(tmp_path):
    A.check_symbols(A.SYMBOLS)
    assert len(A.SYMBOLS) == 9
    data = FakeData()
    for bad in ("SPY", "XLRE", "XLC", "QQQ"):
        with pytest.raises(A.Refused):
            A.check_symbols([bad])
        c, http = client(data, 600)
        with pytest.raises(A.Refused):
            A.fetch_quotes(c, http, tmp_path / bad, symbols=[bad])
    assert data.urls == []


def test_only_windows_e_and_x_are_requested_with_their_exact_times(tmp_path):
    for wid in ("E", "X"):
        A.check_quote_window(wid)
    for bad in ("B0", "E1", "X1", "e"):
        with pytest.raises(A.Refused):
            A.check_quote_window(bad)
    from datetime import time
    with pytest.raises(A.Refused):
        A.check_quote_window("E", time(10, 0), time(10, 5))
    data = FakeData()
    res, gate, http = run_a1(tmp_path, data)
    allowed = {(et_utc(d, w.start), et_utc(d, w.end)) for d in A.DATES for w in A.QUOTE_WINDOWS}
    assert {(p["start"], p["end"]) for p in data.params} == allowed          # 12 date-windows, nothing else
    assert {p["symbols"] for p in data.params} == set(A.SYMBOLS)
    assert {p["feed"] for p in data.params} == {"sip"}
    assert len(res["windows"]) == 108 and http.count == 108                   # 1 page each in this fixture
    assert gate["verdict"] == "NOT CONTRADICTED"


# ------------------------------------------------ signal-bar cutoff

def test_signal_requests_end_at_the_0959_bar_and_a_later_bar_is_never_stored(tmp_path):
    from datetime import time
    A.check_signal_request(time(9, 30), time(9, 59))
    for end in (time(10, 0), time(10, 1), time(15, 59)):
        with pytest.raises(A.Refused):
            A.check_signal_request(time(9, 30), end)
    with pytest.raises(A.Refused):
        A.check_signal_request(time(9, 29), time(9, 59))
    data = FakeData()
    res, agr, http, out = run_a2(tmp_path, data)
    assert {p["end"] for p in data.params} == {et_utc(d, time(9, 59)) for d in A.DATES}
    assert http.count == 12 and agr["measurable_dates"] == 6
    # A provider that returns a 10:00 bar anyway: the response is refused and nothing is written.
    data = FakeData(post_cutoff_bar=True)
    res, agr, http, out = run_a2(tmp_path / "breach", data)
    assert {e["status"] for e in res["requests"].values()} == {"REFUSED (cutoff)"}
    assert not list(out.glob("bars_*.json"))
    assert agr["verdict"] == "UNDETERMINED"


# ------------------------------------------------ request and storage caps

def test_a1_request_cap_stops_at_600_and_leaves_an_undetermined_gate(tmp_path):
    data = FakeData(quote_pages=lambda s, d, w: 10)            # 108 windows x 10 pages = 1,080 > 600
    res, gate, http = run_a1(tmp_path, data)
    assert http.count == 600 and len(data.urls) == 600
    st = [e["status"] for e in res["windows"].values()]
    assert st.count("ok") == 60 and st.count("STOPPED (request cap)") == 1 and st.count("NOT FETCHED") == 47
    assert "request cap" in res["stop_reason"]
    # date-major order: every ETF loses the same late windows
    assert len({v["windows_measured"] for v in gate["etfs"].values()}) <= 2
    assert gate["verdict"] == "UNDETERMINED"                   # a cap is never a pass


def test_a1_and_a2_refuse_a_larger_request_cap(tmp_path):
    c, http = client(FakeData(), 601)
    with pytest.raises(A.Refused):
        A.fetch_quotes(c, http, tmp_path / "x")
    c, http = client(FakeData(), 25, per_cell=2)
    with pytest.raises(A.Refused):
        A.fetch_signal_bars(c, http, tmp_path / "y")
    for per_cell in (None, 3):                                 # no per-cell limit, or a looser one: refused
        data = FakeData()
        c, http = client(data, 24, per_cell=per_cell)
        with pytest.raises(A.Refused):
            A.fetch_signal_bars(c, http, tmp_path / f"z{per_cell}")
        assert data.urls == []


def test_a1_storage_guard_stops_before_the_cap(tmp_path):
    cap = 3_000_000 + A.A1_LOG_RESERVE + 20_000                # 15 pages x 200 kB estimate = 3 MB per window, + logs
    res, gate, http = run_a1(tmp_path, FakeData(), max_bytes=cap)
    assert res["bytes_total"] <= cap and "storage guard" in res["stop_reason"]
    assert gate["verdict"] == "UNDETERMINED"
    full, _, _ = run_a1(tmp_path / "full", FakeData())
    assert full["bytes_total"] <= A.A1_MAX_BYTES and full["stop_reason"] is None and full["logs_stored"]


def test_a2_limits_are_per_cell_and_aggregate(tmp_path):
    # Every cell needs 3 pages: the per-cell limit (2) stops each one; the run still tries all 12 cells.
    res, agr, http, out = run_a2(tmp_path / "p3", FakeData(bar_pages=3))
    st = [e["status"] for e in res["requests"].values()]
    assert st == ["INCOMPLETE (per-cell limit)"] * 12 and http.count == 24 and res["run_complete"]
    assert not list(out.glob("bars_*.json")) and agr["verdict"] == "UNDETERMINED"
    # A rate-limit retry counts against the cell: 429 then 1 page = 2 requests (ok); 429 then 2 pages = 3 (refused).
    res, agr, http, _ = run_a2(tmp_path / "r1", FakeData(bar_429_first=True))
    assert {e["status"] for e in res["requests"].values()} == {"ok"} and http.count == 24
    res, _, http, _ = run_a2(tmp_path / "r2", FakeData(bar_429_first=True, bar_pages=2))
    assert {e["status"] for e in res["requests"].values()} == {"INCOMPLETE (per-cell limit)"} and http.count == 24
    # 12 cells x 2 = 24, so the aggregate cap can only be met, never passed
    assert len(A.DATES) * len(A.SIGNAL_FEEDS) * A.A2_MAX_REQUESTS_PER_CELL == A.A2_MAX_REQUESTS


def test_a2_cell_limit_on_late_dates_vs_a_run_stop_after_four_agreeing_dates(tmp_path):
    late = set(A.DATES[4:])
    # (a) Dates 5-6 exceed the per-cell limit; every cell was still attempted: the D1f rule applies as written.
    res, agr, http, _ = run_a2(tmp_path / "cell", FakeData(bar_pages=lambda d, f: 3 if d in late else 1))
    assert res["run_complete"] and agr["measurable_dates"] == 4 and agr["agreeing_dates"] == 4
    assert agr["verdict"] == "NOT CONTRADICTED"
    # (b) The run is STOPPED by the aggregate cap after 4 complete, agreeing dates (cap 8 <= 24 for the test).
    res, agr, http, _ = run_a2(tmp_path / "stop", FakeData(), cap=8)
    assert http.count == 8 and "request cap" in res["stop_reason"] and not res["run_complete"]
    assert agr["measurable_dates"] == 4 and agr["agreeing_dates"] == 4 and agr["dates_not_fully_attempted"] == 2
    assert agr["verdict"] == "UNDETERMINED (incomplete run)"          # R4: never a favourable verdict after a stop
    # (c) A stop can still settle the unfavourable side: 3 of 4 disagree and only 2 dates remain -> at most 3 agree.
    flip = {(d, "iex", "XLB"): 0.5 for d in A.DATES[:3]}
    _, agr, _, _ = run_a2(tmp_path / "stopbad", FakeData(returns=flip), cap=8)
    assert agr["agreeing_dates"] == 1 and agr["verdict"] == "NOT RUNNABLE LIVE AS SPECIFIED"


def test_a2_storage_is_checked_on_actual_bytes_including_logs(tmp_path):
    _, _, _, out = run_a2(tmp_path / "full", FakeData())
    one = (out / f"bars_{A.DATES[0]}_sip.json").stat().st_size
    keep = A.A2_LOG_RESERVE
    cap = keep + 3 * one + one // 2                           # estimate disabled: only actual bytes can stop it
    res, agr, _, out = run_a2(tmp_path / "cap", FakeData(), max_bytes=cap, reserve_bytes=0, log_reserve=keep)
    st = [e["status"] for e in res["requests"].values()]
    assert "NOT STORED (storage cap)" in st and "actual bytes" in res["stop_reason"]
    assert res["bytes_total"] <= cap and res["logs_stored"] and (out / "request_log.json").exists()
    assert len(list(out.glob("bars_*.json"))) == st.count("ok")
    assert agr["verdict"].startswith("UNDETERMINED")


# ------------------------------------------------ missing quote windows: never padded

def test_missing_and_partial_windows_are_counted_not_padded(tmp_path):
    d0 = A.DATES[0]
    data = FakeData(gap=((d0, "E", "XLB"), 30, 60),            # 30 s with no quote: coverage < 95%
                    quote_pages=lambda s, d, w: 16 if (s, d, w) == ("XLB", A.DATES[1], "X") else 1)  # page cap 15
    res, gate, http = run_a1(tmp_path, data)
    assert res["windows"][f"{A.DATES[1]} X XLB"]["status"] == "INCOMPLETE COVERAGE"
    xlb = gate["etfs"]["XLB"]
    assert xlb["windows_measured"] == 10 and xlb["state"] == "WITHIN THRESHOLD"     # 10 of 12 still enough
    assert xlb["by_date"][d0]["windows_used"] == 1                                    # only X counted on that date
    assert gate["verdict"] == "NOT CONTRADICTED"
    # one more lost window: 9 of 12 -> undetermined, never a pass
    data.gap = None
    data2 = FakeData(quote_pages=lambda s, d, w: 16 if s == "XLB" and d in A.DATES[:3] and w == "E" else 1)
    _, gate2, _ = run_a1(tmp_path / "b", data2)
    assert gate2["etfs"]["XLB"]["windows_measured"] == 9 and gate2["verdict"] == "UNDETERMINED"


def test_access_failure_stops_the_quote_path_without_retry(tmp_path):
    data = FakeData(quote_status=((A.DATES[2], "E", "XLK"), 403))
    res, gate, http = run_a1(tmp_path, data)
    st = [e["status"] for e in res["windows"].values()]
    assert st.count("access failure") == 1 and st.count("ok") == 40 and st.count("NOT REQUESTED") == 67
    assert http.count == 41 and gate["verdict"] == "UNDETERMINED"


# ------------------------------------------------ gate: observed vs assumed, no silent universe change

def test_gate_threshold_and_universe(tmp_path):
    _, ok, _ = run_a1(tmp_path / "ok", FakeData(spread_cents=lambda s, d, w: 2.0))
    assert ok["verdict"] == "NOT CONTRADICTED" and ok["etfs"]["XLF"]["S_bp"] == pytest.approx(2.0, abs=1e-3)
    wide = lambda s, d, w: 5.0 if (s, d, w) == ("XLB", A.DATES[4], "X") else 2.0     # one bad window, one ETF
    _, bad, _ = run_a1(tmp_path / "bad", FakeData(spread_cents=wide))
    assert bad["verdict"] == "NOT ESTABLISHED (cost)" and bad["etfs"]["XLB"]["state"] == "ABOVE THRESHOLD"
    assert set(bad["etfs"]) == set(A.SYMBOLS) and bad["universe_changed"] is False   # nobody is dropped
    # worst day, not median: E 2 bp and X 5 bp on that day -> daily mean 3.20 bp (time-weighted 181 s / 121 s)
    assert bad["etfs"]["XLB"]["S_bp"] == pytest.approx((2 * 181 + 5 * 121) / 302, abs=0.01)
    # 4 bp in that one window would give a daily mean of 2.80 bp: within 3.0, because E and X are pooled per day
    _, near, _ = run_a1(tmp_path / "near", FakeData(spread_cents=lambda s, d, w: 4.0 if (s, d, w) == ("XLB", A.DATES[4], "X") else 2.0))
    assert near["verdict"] == "NOT CONTRADICTED" and near["etfs"]["XLB"]["S_bp"] == pytest.approx(2.80, abs=0.01)


def test_threshold_boundary_is_inclusive():
    def per(bp):
        stats = {"measured": True, "headline_seconds": 100.0, "spread": {"bp": {"tw_mean": round(bp, 4)}}}
        return {f"{d} {w.id} {s}": {"fetch_status": "ok", "stats": stats, "exact": {"bp_seconds": bp * 100, "seconds": 100.0}}
                for d in A.DATES for w in A.QUOTE_WINDOWS for s in A.SYMBOLS}
    done = {"run_complete": True, "logs_stored": True, "stop_reason": None, "stopped_paths": {},
            "windows": {f"{d} {w.id} {s}": {"status": "ok"} for d in A.DATES for w in A.QUOTE_WINDOWS for s in A.SYMBOLS}}
    _gate = A.cost_gate
    A_cost_gate = lambda per_, **kw: _gate(per_, done, **kw)
    assert A_cost_gate(per(3.0))["verdict"] == "NOT CONTRADICTED"
    assert A_cost_gate(per(3.0001))["verdict"] == "NOT ESTABLISHED (cost)"
    # R1: 3.00004 displays as 3.0 at 4 decimals but is above 3.0, so it fails; the display flag says so
    g = A_cost_gate(per(3.00004))
    assert g["verdict"] == "NOT ESTABLISHED (cost)" and g["etfs"]["XLB"]["S_bp"] == 3.0
    assert g["etfs"]["XLB"]["display_rounds_to_threshold"] is True


def test_measured_spread_and_assumed_slippage_stay_separate(tmp_path):
    _, g, _ = run_a1(tmp_path, FakeData())
    assert "S_bp" in g["etfs"]["XLE"] and "slippage" not in json.dumps(g["etfs"])
    assert g["assumed_not_measured"]["stress"] == {"slippage_bp_per_side": 2.0, "sell_fee_bp": 0.6}
    assert g["planning_total_stress_bp"]["XLE"] == pytest.approx(g["etfs"]["XLE"]["S_bp"] + 4.6, abs=1e-6)
    assert "ASSUMED" in g["planning_note"] and "not a measured cost" in g["planning_note"]


def test_relative_to_spy_uses_the_pilot_reference_without_fetching_spy(tmp_path):
    data = FakeData()
    res, _, _ = run_a1(tmp_path, data)
    g = A.cost_gate(A.analyze_quotes(res, tmp_path / "a1"), res, spy_reference_bp=0.5)
    assert g["etfs"]["XLU"]["relative_to_spy"] == pytest.approx(4.0, abs=0.01)
    assert "SPY" not in {p["symbols"] for p in data.params}


# ------------------------------------------------ feed comparison (signal ranks only)

def test_leader_agreement_rules(tmp_path):
    _, agr, _, _ = run_a2(tmp_path / "all", FakeData())
    assert agr["verdict"] == "NOT CONTRADICTED" and agr["agreeing_dates"] == 6
    # IEX history missing 2016-2019 -> only 2 measurable dates
    _, agr, _, _ = run_a2(tmp_path / "noiex", FakeData(iex_unavailable_years=(2016, 2017, 2018, 2019)))
    assert agr["measurable_dates"] == 2 and agr["verdict"] == "UNDETERMINED"
    assert agr["per_date"]["2016-03-28"]["iex"]["status"] == "UNAVAILABLE"
    # one missing IEX minute for one ETF: that date has no IEX rank (no trade), it is not padded
    _, agr, _, _ = run_a2(tmp_path / "gap", FakeData(missing_bar=(A.DATES[0], "iex", "XLK", 12)))
    assert agr["per_date"][A.DATES[0]]["measurable"] is False and agr["iex_complete_share"][A.DATES[0]] == 8 / 9
    # IEX leader differs on 3 of 6 dates -> agrees on 3 < 4
    flip = {(d, "iex", "XLB"): 0.5 for d in A.DATES[:3]}
    _, agr, _, _ = run_a2(tmp_path / "flip", FakeData(returns=flip))
    assert agr["agreeing_dates"] == 3 and agr["verdict"] == "NOT RUNNABLE LIVE AS SPECIFIED"


def test_rank_uses_0930_open_and_0959_close_only():
    d = A.DATES[0]
    open_ = datetime.fromisoformat(f"{d}T09:30:00").replace(tzinfo=ET)
    bars = {s: [{"t": ts(open_ + timedelta(minutes=i)), "o": 10.0, "c": 11.0 if i == 29 else 99.0} for i in range(30)]
            for s in A.SYMBOLS}
    r = A.ranks(d, bars)
    assert r["XLB"] == pytest.approx(0.1)
    assert A.leader(r) == (None, "tie for first")              # a tie is no leader, never a guess


# ------------------------------------------------ R1: unrounded comparison, end to end

def test_unrounded_spread_decides_the_gate_end_to_end(tmp_path):
    # SYNTHETIC: bid 99.9837 / ask 100.0137 -> 3 cents on a 99.9987 midpoint = 3.000039 bp, shown as 3.0000
    px = lambda s, d, w: (99.9837, 100.0137) if s == "XLB" else None
    res, g, _ = run_a1(tmp_path, FakeData(quote_prices=px))
    per = A.analyze_quotes(res, tmp_path / "a1")
    any_w = per[f"{A.DATES[0]} E XLB"]
    assert any_w["stats"]["spread"]["bp"]["tw_mean"] == 3.0                 # the reused method rounds to 4 decimals
    assert any_w["exact"]["bp_seconds"] / any_w["exact"]["seconds"] == pytest.approx(3.000039, abs=1e-6)
    xlb = g["etfs"]["XLB"]
    assert xlb["S_bp"] == 3.0 and xlb["S_bp_exact"] > 3.0 and xlb["state"] == "ABOVE THRESHOLD"
    assert g["verdict"] == "NOT ESTABLISHED (cost)"


def test_unrounded_value_reproduces_the_pilot_method(tmp_path):
    wide = lambda s, d, w: 5.0 if (s, d, w) == ("XLB", A.DATES[4], "X") else 2.0
    res, _, _ = run_a1(tmp_path, FakeData(spread_cents=wide, gap=((A.DATES[1], "E", "XLK"), 3, 9)))
    per = A.analyze_quotes(res, tmp_path / "a1")
    for e in per.values():
        st, ex = e["stats"], e["exact"]
        assert abs(ex["bp_seconds"] / ex["seconds"] - st["spread"]["bp"]["tw_mean"]) <= A.CROSSCHECK_TOL_BP
        assert ex["seconds"] == pytest.approx(st["headline_seconds"], abs=1e-6)


# ------------------------------------------------ R2: A1 storage on actual bytes, logs included

def test_a1_storage_is_checked_on_actual_bytes_before_a_file_is_accepted(tmp_path):
    full, _, _ = run_a1(tmp_path / "full", FakeData())
    sizes = [e["bytes"] for e in full["windows"].values()]
    on_disk = sum((tmp_path / "full" / "a1" / n).stat().st_size for n in A.LOG_FILES)
    assert full["bytes_total"] == sum(sizes) + on_disk
    cap = 50_000 + 5 * max(sizes)                         # estimate disabled: only the actual-bytes check can stop it
    res, gate, _ = run_a1(tmp_path / "cap", FakeData(), max_bytes=cap, reserve_per_page=0, log_reserve=50_000)
    st = [e["status"] for e in res["windows"].values()]
    assert st.count("NOT STORED (storage cap)") == 1 and "actual bytes" in res["stop_reason"]
    assert len(list((tmp_path / "cap" / "a1").glob("quotes_*.json.gz"))) == st.count("ok")
    assert res["bytes_total"] <= cap and res["logs_stored"]
    assert gate["verdict"] == "UNDETERMINED" and not gate["run_complete"]


def test_logs_that_would_pass_the_cap_are_not_stored_and_the_run_is_incomplete(tmp_path):
    ref, _, _ = run_a1(tmp_path / "ref", FakeData(), dates=A.DATES[:1])
    data_bytes = ref["bytes_total_before_logs"]
    logs = ref["bytes_total"] - data_bytes
    cap = data_bytes + logs // 2                              # all data fits; the logs do not (no room kept for them)
    res, gate, _ = run_a1(tmp_path / "cap", FakeData(), dates=A.DATES[:1], max_bytes=cap, reserve_per_page=0, log_reserve=0)
    assert res["stop_reason"] is not None and "logs not stored" in res["stop_reason"]
    assert res["logs_stored"] is False and not res["run_complete"] and res["bytes_total"] <= cap
    assert not any((tmp_path / "cap" / "a1" / n).exists() for n in A.LOG_FILES)
    assert gate["verdict"] == "UNDETERMINED"                 # missing logs: the run never counts as complete


# ------------------------------------------------ R5: no outcome return from the E/X quotes

def test_gate_ignores_price_levels_so_no_entry_to_exit_move_can_enter_it(tmp_path):
    # SYNTHETIC: X quotes 10% above E quotes, same 2 bp spread. An outcome return would differ; the gate must not.
    flat = lambda s, d, w: (99.99, 100.01)
    up = lambda s, d, w: (99.99, 100.01) if w == "E" else (109.989, 110.011)
    _, g0, _ = run_a1(tmp_path / "flat", FakeData(quote_prices=flat))
    _, g1, _ = run_a1(tmp_path / "up", FakeData(quote_prices=up))
    for s in A.SYMBOLS:
        assert g1["etfs"][s]["S_bp_exact"] == pytest.approx(g0["etfs"][s]["S_bp_exact"], abs=1e-9)
    assert g0["verdict"] == g1["verdict"]


def test_outputs_carry_no_price_level_or_return_and_code_reads_prices_in_one_place(tmp_path):
    import ast
    import inspect
    res, g, _ = run_a1(tmp_path, FakeData())
    per = A.analyze_quotes(res, tmp_path / "a1")
    for obj in (per, g):
        A.check_no_outcome_fields(obj)
    with pytest.raises(A.OutcomeFieldRefused):
        A.check_no_outcome_fields({"etfs": {"XLB": {"outcome_return": 0.01}}})
    # The ask-price field "ap" is read only inside headline_exact (window_stats is the project's own, unchanged).
    # ("bp" is not checked this way: it is also the key of the basis-point block in window_stats output.)
    tree = ast.parse(inspect.getsource(A))
    users = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
             for n in ast.walk(fn) if isinstance(n, ast.Constant) and n.value == "ap"}
    assert users == {"headline_exact"}
    assert "return" in A.FORBIDDEN_OUTPUT_KEYS and "no entry-to-exit return" in A.LABEL


# ------------------------------------------------ Revision 3: the cost gate uses the fetch's completion status

WIDE_XLB = lambda s, d, w: 5.0 if (s, d, w) == ("XLB", A.DATES[3], "X") else 2.0   # conclusive: a fully tried day


def _logs_over_budget(tmp_path, data_fn):
    ref, _, _ = run_a1(tmp_path / "ref", FakeData(spread_cents=data_fn))
    cap = ref["bytes_total_before_logs"] + (ref["bytes_total"] - ref["bytes_total_before_logs"]) // 2
    return run_a1(tmp_path / "cap", FakeData(spread_cents=data_fn), max_bytes=cap, reserve_per_page=0, log_reserve=0)


def test_all_108_windows_fetched_but_logs_over_budget_is_an_incomplete_run(tmp_path):
    res, gate, _ = _logs_over_budget(tmp_path / "flat", lambda s, d, w: 2.0)
    assert [e["status"] for e in res["windows"].values()] == ["ok"] * 108       # every window fetched and stored
    assert res["logs_stored"] is False and not res["run_complete"]
    assert gate["completion"]["untried"] == [] and gate["run_complete"] is False  # complete data, incomplete run
    assert {v["state"] for v in gate["etfs"].values()} == {"UNDETERMINED (incomplete run)"}
    assert gate["verdict"] == "UNDETERMINED"
    # R4 exception: an ETF above 3.0 bp on a fully tried day stays conclusive
    _, bad, _ = _logs_over_budget(tmp_path / "wide", WIDE_XLB)
    assert bad["etfs"]["XLB"]["state"] == "ABOVE THRESHOLD" and bad["verdict"] == "NOT ESTABLISHED (cost)"
    assert bad["etfs"]["XLE"]["state"] == "UNDETERMINED (incomplete run)"


def test_provider_refusal_on_the_last_window_is_an_incomplete_run(tmp_path):
    last = (A.DATES[5], "X", "XLY")
    res, gate, http = run_a1(tmp_path / "flat", FakeData(quote_status=(last, 403)))
    st = [e["status"] for e in res["windows"].values()]
    assert st.count("ok") == 107 and st[-1] == "access failure" and http.count == 108
    assert gate["completion"]["untried"] == [" ".join(last)]
    xly = gate["etfs"]["XLY"]
    assert xly["windows_measured"] == 11 and xly["state"] == "UNDETERMINED (incomplete run)"   # 11 >= 10, still no pass
    assert gate["verdict"] == "UNDETERMINED"
    # R4 exception applies: XLB above 3.0 on a fully tried day
    _, bad, _ = run_a1(tmp_path / "wide", FakeData(quote_status=(last, 403), spread_cents=WIDE_XLB))
    assert bad["verdict"] == "NOT ESTABLISHED (cost)" and bad["etfs"]["XLB"]["state"] == "ABOVE THRESHOLD"
    # R4 exception does NOT apply: XLY's only wide window is E on the day whose X window was refused
    e_wide = lambda s, d, w: 5.0 if (s, d, w) == ("XLY", A.DATES[5], "E") else 2.0
    _, open_, _ = run_a1(tmp_path / "open", FakeData(quote_status=(last, 403), spread_cents=e_wide))
    assert open_["etfs"]["XLY"]["by_date"][A.DATES[5]]["day_fully_tried"] is False
    assert open_["etfs"]["XLY"]["S_bp_exact"] > 3.0 and open_["etfs"]["XLY"]["state"] == "UNDETERMINED (incomplete run)"
    assert open_["verdict"] == "UNDETERMINED"


def test_a_scheduled_window_missing_from_the_fetch_record_counts_as_untried(tmp_path):
    res, _, _ = run_a1(tmp_path, FakeData())
    key = f"{A.DATES[2]} E XLK"
    del res["windows"][key]                                   # e.g. a truncated or edited fetch record
    gate = A.cost_gate(A.analyze_quotes(res, tmp_path / "a1"), res)
    assert gate["completion"]["untried"] == [key] and gate["verdict"] == "UNDETERMINED"
    assert gate["etfs"]["XLK"]["by_date"][A.DATES[2]]["day_fully_tried"] is False


def test_logs_and_findings_are_outputs_raw_inputs_are_kept(tmp_path):
    res, gate, _ = run_a1(tmp_path, FakeData())
    out = tmp_path / "a1"
    for name in A.LOG_FILES:                                  # logs: checked, no price level or return
        A.check_no_outcome_fields(json.loads((out / name).read_text(encoding="utf-8")))
    raw = json.loads(gzip.decompress((out / res["windows"][f"{A.DATES[0]} E XLB"]["file"]).read_bytes()))
    assert {"bp", "ap"} <= set(raw[0])                        # raw quotes retained as fetched (inputs)
    with pytest.raises(A.OutcomeFieldRefused):
        A.write_logs(tmp_path / "x", {"stop_reason": None, "price": 100.0}, [], 10**6)
