"""Market Intelligence > Macro Event Replay (trading/dashboard/market_intel.py, GET /api/market-intel).

Every bar, quote, manifest and calendar entry below is SYNTHETIC, written to a temporary folder and labelled as such.
None of it is market evidence. No network request is made, no broker code or credentials are touched, and the
repository's own data/ folder is never read or written by these tests (except the read-only static source check)."""

import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from trading.dashboard import market_intel as M

SYNTH = "SYNTHETIC TEST FIXTURE - not market data"
MIN = timedelta(minutes=1)


def utc(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def write_series(root: Path, symbol="SPY", folder_feed="sip", adjustment="raw", bars=(), manifest_extra=None,
                 drop=("",), quotes=None):
    """Synthetic series: raw/minute_all_hours_<YYYY-MM>.csv with one bar per given minute (price drifts 0.01 per bar)."""
    d = root / symbol / folder_feed / adjustment
    (d / "raw").mkdir(parents=True, exist_ok=True)
    m = {"_label": SYNTH, "source": "synthetic", "symbol": symbol, "requested_feed": folder_feed,
         "actual_feed": f"{folder_feed} (synthetic)", "adjustment": adjustment, "retrieved_utc": "2030-01-01T00:00:00Z",
         "sessions": {}}
    for k in drop:
        m.pop(k, None)
    m.update(manifest_extra or {})
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    by_month = {}
    for i, t in enumerate(sorted(bars)):
        by_month.setdefault(t.strftime("%Y-%m"), []).append((t, 100 + i * 0.01))
    for ym, rows in by_month.items():
        lines = ["c,h,l,n,o,t,v,vw"] + [f"{p:.2f},{p + 0.05:.2f},{p - 0.05:.2f},10,{p:.2f},"
                                        f"{t.strftime('%Y-%m-%dT%H:%M:%SZ')},1000,{p:.2f}" for t, p in rows]
        (d / "raw" / f"minute_all_hours_{ym}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if quotes is not None:
        (d / "quotes").mkdir(exist_ok=True)
        for day, rows in quotes.items():
            (d / "quotes" / f"{day}.csv").write_text(
                "timestamp_utc,bid,ask\n" + "".join(f"{t},{b},{a}\n" for t, b, a in rows), encoding="utf-8")
    return d


def minutes(a: str, b: str):
    t, end, out = utc(a), utc(b), []
    while t < end:
        out.append(t)
        t += MIN
    return out


def write_calendar(path: Path, entries):
    path.write_text(json.dumps({"_label": SYNTH, "fixture": True, "verified_against_source": False,
                                "entries": entries}), encoding="utf-8")
    return path


def ev(eid, wall, **kw):
    return {"id": eid, "release": f"Synthetic release {eid}", "scheduled_et": wall,
            "source_url": "https://example.invalid/synthetic", "forecast": None, "actual": None, "previous": None} | kw


def replay(tmp_path, entries, event, symbol="SPY"):
    p = M.collect(event=event, calendar_path=write_calendar(tmp_path / "cal.json", entries), history_root=tmp_path / "h")
    return p, p["replay"]["series"][symbol]


# ------------------------------------------------------------------------------------------- pre-market release

def test_pre_market_0830_release_is_centred_and_labelled(tmp_path):
    # 2016-02-05 is EST: 08:30 ET = 13:30 UTC. Window 08:00-09:30 ET is entirely pre-market.
    write_series(tmp_path / "h", bars=minutes("2016-02-05T12:00:00Z", "2016-02-05T21:00:00Z"))
    p, [s] = replay(tmp_path, [ev("pm", "2016-02-05T08:30")], "pm")
    assert p["mode"] == "HISTORICAL_REPLAY" and "HISTORICAL REPLAY" in p["label"]
    e = p["replay"]["event"]
    assert e["release_utc"] == "2016-02-05T13:30:00Z" and e["utc_offset"] == "UTC-5 (EST)"
    assert s["status"] == "COMPLETE" and s["release_phase"] == "pre-market"
    assert s["window_start_utc"] == "2016-02-05T13:00:00Z" and s["window_end_utc"] == "2016-02-05T14:30:00Z"
    assert s["coverage"]["minutes_by_phase"] == {"pre-market": 90}
    assert s["feed_label"] == "sip (synthetic)"                    # from provenance, verbatim
    assert s["reference"] == {"bar_utc": "2016-02-05T13:29:00Z", "close": pytest.approx(100.89)}   # 90th synthetic bar
    ch = {c["after_min"]: c for c in s["recorded_changes"]}
    assert ch[1]["bar_utc"] == "2016-02-05T13:30:00Z" and ch[1]["change"] == pytest.approx(0.01)
    assert ch[30]["change"] == pytest.approx(0.30)
    assert len(s["bars"]) == 90 and s["bars"][0]["phase"] == "pre-market"
    # forecast / actual / previous are not stored -> stay blank
    assert e["forecast"] is None and e["actual"] is None and e["previous"] is None
    # symbols without stored bars are reported, not filled
    assert p["replay"]["series"]["QQQ"] == [] and p["replay"]["series"]["IWM"] == []
    assert {x["symbol"]: x["stored"] for x in p["symbols"]} == {"SPY": True, "QQQ": False, "IWM": False}


def test_release_straddling_the_open_tags_each_minute_by_phase(tmp_path):
    write_series(tmp_path / "h", bars=minutes("2016-02-05T13:00:00Z", "2016-02-05T21:00:00Z"))
    _, [s] = replay(tmp_path, [ev("op", "2016-02-05T09:45")], "op")
    assert s["release_phase"] == "regular"
    assert s["coverage"]["minutes_by_phase"] == {"pre-market": 15, "regular": 75}


# ------------------------------------------------------------------------------------------- missing data

def test_missing_minutes_are_reported_and_never_filled(tmp_path):
    bars = [t for t in minutes("2016-02-05T12:00:00Z", "2016-02-05T21:00:00Z")
            if not utc("2016-02-05T13:30:00Z") <= t < utc("2016-02-05T13:35:00Z")]
    write_series(tmp_path / "h", bars=bars)
    _, [s] = replay(tmp_path, [ev("gap", "2016-02-05T08:30")], "gap")
    assert s["status"] == "PARTIAL" and s["coverage"]["missing_minutes"] == 5
    assert s["coverage"]["missing_ranges"] == [{"from_utc": "2016-02-05T13:30:00Z", "to_utc": "2016-02-05T13:35:00Z",
                                                "minutes": 5}]
    ch = {c["after_min"]: c for c in s["recorded_changes"]}
    assert ch[1]["close"] is None and ch[1]["change"] is None and "no bar" in ch[1]["note"]
    assert ch[5]["close"] is None                                  # 13:34 bar is missing too
    assert ch[15]["change"] is not None
    assert len(s["bars"]) == 85                                    # no interpolated bars
    assert not any(utc("2016-02-05T13:30:00Z") <= utc(b["t"]) < utc("2016-02-05T13:35:00Z") for b in s["bars"])


def test_empty_window_names_the_next_stored_bar(tmp_path):
    # Bars stored only from the 09:30 open: an 08:30 release has nothing in its window.
    write_series(tmp_path / "h", bars=minutes("2016-02-01T14:30:00Z", "2016-02-01T21:00:00Z")
                 + minutes("2016-02-05T14:30:00Z", "2016-02-05T21:00:00Z"))
    _, [s] = replay(tmp_path, [ev("e", "2016-02-05T08:30")], "e")
    assert s["status"] == "NO BARS IN WINDOW" and s["coverage"]["present_minutes"] == 0
    assert s["coverage"]["next_bar_after_window_utc"] == "2016-02-05T14:30:00Z"
    assert s["reference"] is None and all(c["change"] is None for c in s["recorded_changes"])


def test_release_before_the_first_bar_shows_the_gap(tmp_path):
    write_series(tmp_path / "h", bars=minutes("2016-01-04T14:30:00Z", "2016-01-04T15:00:00Z"))
    _, [s] = replay(tmp_path, [ev("old", "2015-12-16T14:00")], "old")
    assert s["status"] == "BEFORE DATA" and s["first_available_bar_utc"] == "2016-01-04T14:30:00Z"
    assert "first available bar 2016-01-04T14:30:00Z" in s["reason"] and s["gap_minutes"] > 0
    assert "bars" not in s and "coverage" not in s


def test_held_out_period_is_withheld_even_when_bars_are_stored(tmp_path):
    write_series(tmp_path / "h", bars=minutes("2016-01-04T14:30:00Z", "2016-01-04T14:40:00Z")
                 + minutes("2022-03-10T13:00:00Z", "2022-03-10T15:00:00Z"))
    _, [s] = replay(tmp_path, [ev("val", "2022-03-10T08:30")], "val")
    assert s["status"] == "WITHHELD" and "validation" in s["reason"] and "bars" not in s
    for k in ("first_available_bar_utc", "last_available_bar_utc", "bar_source", "coverage", "window_start_utc"):
        assert k not in s, k                                       # status only, no bar metadata


def test_validation_bar_never_leaks_into_a_last_development_day_replay(tmp_path):
    # Development ends 2021-12-31; 2022-01-03 is the first validation session. The 15:30 ET release on 2021-12-31 has a
    # window to 16:30 ET, so the last 30 minutes have no bar and the next-bar search runs: it must stop at the period end.
    bars = minutes("2021-12-31T14:30:00Z", "2021-12-31T21:00:00Z") + minutes("2022-01-03T14:30:00Z", "2022-01-03T14:35:00Z")
    write_series(tmp_path / "h", bars=bars)
    entries = [ev("last-dev", "2021-12-31T15:30"), ev("first-val", "2022-01-03T09:37")]
    p, [s] = replay(tmp_path, entries, "last-dev")
    assert s["status"] == "PARTIAL" and s["coverage"]["missing_minutes"] == 30
    assert s["last_available_bar_utc"] == "2021-12-31T20:59:00Z"
    assert s["coverage"]["next_bar_after_window_utc"] is None
    assert s["bars"][-1]["t"] == "2021-12-31T20:59:00Z"
    _, [w] = replay(tmp_path, entries, "first-val")
    assert w["status"] == "WITHHELD" and "first_available_bar_utc" not in w and "last_available_bar_utc" not in w
    lst = M.collect(calendar_path=tmp_path / "cal.json", history_root=tmp_path / "h")
    for payload in (p, lst, M.collect(event="first-val", calendar_path=tmp_path / "cal.json", history_root=tmp_path / "h")):
        text = json.dumps(payload)
        # the only 2022-01-03 strings allowed are the calendar entry's own scheduled/release time and the withheld reason
        text = text.replace("2022-01-03T09:37", "").replace("2022-01-03T14:37:00Z", "").replace("release date 2022-01-03", "")
        assert "2022-01-03" not in text


def test_before_data_names_the_first_development_bar_not_an_earlier_one(tmp_path):
    # A synthetic bar before the development period (2015-12-31) must not count as the first available bar.
    write_series(tmp_path / "h", bars=minutes("2015-12-31T15:00:00Z", "2015-12-31T15:05:00Z")
                 + minutes("2016-01-04T14:30:00Z", "2016-01-04T15:00:00Z"))
    _, [s] = replay(tmp_path, [ev("old", "2015-12-16T14:00")], "old")
    assert s["status"] == "BEFORE DATA" and s["first_available_bar_utc"] == "2016-01-04T14:30:00Z"


# ------------------------------------------------------------------------------------------- rescheduled

def test_rescheduled_event_centres_on_the_actual_release(tmp_path):
    write_series(tmp_path / "h", bars=minutes("2019-01-30T12:00:00Z", "2019-01-30T15:00:00Z")
                 + minutes("2019-02-28T12:00:00Z", "2019-02-28T15:00:00Z"))
    entry = ev("gdp", "2019-02-28T08:30", status="rescheduled", original_scheduled_et="2019-01-30T08:30")
    p, [s] = replay(tmp_path, [entry], "gdp")
    e = p["replay"]["event"]
    assert e["status"] == "rescheduled" and e["original_utc"] == "2019-01-30T13:30:00Z"
    assert e["release_utc"] == "2019-02-28T13:30:00Z" and s["window_start_utc"] == "2019-02-28T13:00:00Z"
    assert all(b["t"].startswith("2019-02-28") for b in s["bars"])


def test_rescheduled_entry_without_original_time_is_rejected_visibly(tmp_path):
    p = M.collect(calendar_path=write_calendar(tmp_path / "c.json", [ev("bad", "2019-02-28T08:30", status="rescheduled"),
                                                                     ev("ok", "2019-02-28T10:00")]),
                  history_root=tmp_path / "none")
    assert [e["id"] for e in p["events"]] == ["ok"]
    assert any("original_scheduled_et" in x for x in p["calendar"]["errors"])


# ------------------------------------------------------------------------------------------- daylight saving

def test_daylight_saving_boundary_shifts_the_utc_time(tmp_path):
    # DST began Sunday 2016-03-13. 14:00 ET is 19:00 UTC on Friday 03-11 and 18:00 UTC on Monday 03-14.
    write_series(tmp_path / "h", bars=minutes("2016-03-11T14:30:00Z", "2016-03-11T21:00:00Z")
                 + minutes("2016-03-14T13:30:00Z", "2016-03-14T20:00:00Z"))
    entries = [ev("before", "2016-03-11T14:00"), ev("after", "2016-03-14T14:00")]
    p, [a] = replay(tmp_path, entries, "before")
    _, [b] = replay(tmp_path, entries, "after")
    assert p["events"][0]["release_utc"] == "2016-03-11T19:00:00Z" and p["events"][0]["utc_offset"] == "UTC-5 (EST)"
    assert p["events"][1]["release_utc"] == "2016-03-14T18:00:00Z" and p["events"][1]["utc_offset"] == "UTC-4 (EDT)"
    assert a["status"] == b["status"] == "COMPLETE"
    assert a["window_start_utc"] == "2016-03-11T18:30:00Z" and b["window_start_utc"] == "2016-03-14T17:30:00Z"
    assert a["release_phase"] == b["release_phase"] == "regular"
    assert b["session"]["open_utc"] == "2016-03-14T13:30:00Z"     # exchange calendar follows EDT too


def test_nonexistent_wall_clock_time_is_refused():
    with pytest.raises(ValueError, match="daylight-saving gap"):
        M.et_to_utc("2016-03-13T02:30")
    assert M.et_to_utc("2016-11-06T12:00") == utc("2016-11-06T17:00:00Z")   # back on EST


# ------------------------------------------------------------------------------------------- provenance and spreads

def test_feed_comes_from_provenance_never_from_the_folder_name(tmp_path):
    bars = minutes("2016-02-05T13:00:00Z", "2016-02-05T14:30:00Z")
    write_series(tmp_path / "h", bars=bars, drop=("actual_feed",))
    _, [s] = replay(tmp_path, [ev("f", "2016-02-05T08:30")], "f")
    assert s["feed_label"] == "sip (requested; served feed not recorded)"
    write_series(tmp_path / "h2", bars=bars, drop=("actual_feed", "requested_feed"))
    p = M.collect(event="f", calendar_path=tmp_path / "cal.json", history_root=tmp_path / "h2")
    assert p["replay"]["series"]["SPY"][0]["feed_label"] == "not recorded in provenance"


def test_spreads_only_when_quotes_cover_the_whole_window(tmp_path):
    bars = minutes("2016-02-05T13:00:00Z", "2016-02-05T14:30:00Z")
    full = [(t.strftime("%Y-%m-%dT%H:%M:%SZ"), 100.0, 100.02) for t in bars]
    write_series(tmp_path / "none", bars=bars)
    write_series(tmp_path / "part", bars=bars, quotes={"2016-02-05": full[:60]})
    write_series(tmp_path / "full", bars=bars, quotes={"2016-02-05": full})
    cal = write_calendar(tmp_path / "cal.json", [ev("q", "2016-02-05T08:30")])
    get = lambda r: M.collect(event="q", calendar_path=cal, history_root=tmp_path / r)["replay"]["series"]["SPY"][0]["spread"]
    assert get("none") == {"available": False, "reason": "not available: no bid/ask quotes are stored for this series"}
    assert get("part")["available"] is False and "60 of 90" in get("part")["reason"]
    f = get("full")
    assert f["available"] is True and f["median"] == pytest.approx(0.02) and len(f["per_minute"]) == 90


def test_unknown_event_and_bad_id(tmp_path):
    cal = write_calendar(tmp_path / "cal.json", [ev("x", "2016-02-05T08:30")])
    assert M.collect(event="nope", calendar_path=cal, history_root=tmp_path)["error"] == "unknown event"
    assert M.collect(event="../etc", calendar_path=cal, history_root=tmp_path)["error"] == "unknown event"


# ------------------------------------------------------------------------------------------- boundaries

def test_shipped_calendar_fixture_is_labelled_and_leaves_values_blank():
    cal = M.load_calendar()
    assert cal["errors"] == [] and cal["fixture"] is True and cal["verified_against_source"] is True
    assert "FIXTURE" in cal["label"]
    official = ("https://www.bls.gov/news.release/archives/", "https://www.federalreserve.gov/newsevents/pressreleases/",
                "https://www.federalreserve.gov/monetarypolicy/fomcpresconf", "https://www.bea.gov/news/")
    for e in cal["entries"]:
        assert e["source_url"].startswith(official), e["source_url"]          # a specific archived release, not a hub page
        assert e["source_check"] and "checked" in e["source_check"]
        assert "not confirmed" not in e["source_check"]                      # every date and time confirmed at its source
        assert e["forecast"] is None and e["actual"] is None and e["previous"] is None
    dec = next(e for e in cal["entries"] if e["id"] == "fomc-2015-12-16")
    assert dec["source_url"] == "https://www.federalreserve.gov/monetarypolicy/fomcpresconf20151216.htm"
    assert dec["scheduled_et"] == "2015-12-16T14:00" and "2:00 p.m." in dec["source_check"]
    assert any(e["status"] == "rescheduled" for e in cal["entries"])


def test_module_has_no_network_broker_or_credential_code():
    src = Path(M.__file__).read_text(encoding="utf-8")
    for bad in ("alpaca_client", "paper_adapter", "trading.operations", "safety", "requests", "urllib", "http.client",
                "socket", "APCA_", "load_dotenv", "os.environ", "submit_order", ".write_text", "open(path_s, \"w"):
        assert bad not in src, bad


def test_api_serves_the_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_OPS_DIR", str(tmp_path / "ops"))
    write_series(tmp_path / "h", bars=minutes("2016-02-05T12:00:00Z", "2016-02-05T15:00:00Z"))
    monkeypatch.setattr(M, "CALENDAR_PATH", write_calendar(tmp_path / "cal.json", [ev("pm", "2016-02-05T08:30")]))
    monkeypatch.setattr(M, "HISTORY_DIR", tmp_path / "h")
    from trading.dashboard.server import DEFAULT_CONFIG, create_server
    httpd, ctrl, stop = create_server(DEFAULT_CONFIG, 0, 3600, run_jobs=False, supervise_monitor=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/api/market-intel"
    try:
        with urllib.request.urlopen(base, timeout=60) as r:
            lst = json.loads(r.read())
        with urllib.request.urlopen(base + "?event=pm", timeout=60) as r:
            one = json.loads(r.read())
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(base + "?event=missing", timeout=60)
        assert err.value.code == 404
        req = urllib.request.Request(base, data=b"{}", method="POST", headers={"Content-Type": "application/json",
                                                                             "X-Dashboard-Control": "1"})
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=60)
        assert err.value.code == 404                                  # GET only; nothing to change
    finally:
        stop.set(); httpd.shutdown(); httpd.server_close()
    assert [e["id"] for e in lst["events"]] == ["pm"] and lst["replay"] is None
    assert one["replay"]["series"]["SPY"][0]["status"] == "COMPLETE"


# ------------------------------------------------------------------------------------------- files outside the period

@pytest.fixture
def opened(monkeypatch):
    """Records every file the module opens (the module's own `open`), with the bar cache cleared before and after."""
    import builtins
    seen = []

    def spy(path, *a, **kw):
        seen.append(Path(path).name)
        return builtins.open(path, *a, **kw)

    M._read_csv.cache_clear()
    monkeypatch.setattr(M, "open", spy, raising=False)
    yield seen
    M._read_csv.cache_clear()


def test_validation_month_file_is_never_opened(tmp_path, opened):
    # Synthetic December 2021 (development) and January 2022 (validation) raw files. The list, the last-development-day
    # replay (whose next-bar search reaches past the period end) and a withheld validation event must not open the
    # January 2022 file at all.
    write_series(tmp_path / "h", bars=minutes("2021-12-30T14:30:00Z", "2021-12-30T21:00:00Z")
                 + minutes("2021-12-31T14:30:00Z", "2021-12-31T21:00:00Z")
                 + minutes("2022-01-03T14:30:00Z", "2022-01-03T21:00:00Z"))
    assert (tmp_path / "h" / "SPY" / "sip" / "raw" / "raw" / "minute_all_hours_2022-01.csv").is_file()
    cal = write_calendar(tmp_path / "cal.json", [ev("last-dev", "2021-12-31T15:30"), ev("first-val", "2022-01-03T10:00")])
    for event in (None, "last-dev", "first-val"):
        M.collect(event=event, calendar_path=cal, history_root=tmp_path / "h")
    assert "minute_all_hours_2021-12.csv" in opened                     # the spy does see the files that are read
    assert "minute_all_hours_2022-01.csv" not in opened


def test_file_eligibility_uses_new_york_session_dates():
    assert M.eligible(Path("minute_all_hours_2021-12.csv")) and M.eligible(Path("minute_all_hours_2016-01.csv"))
    assert not M.eligible(Path("minute_all_hours_2022-01.csv")) and not M.eligible(Path("minute_all_hours_2015-12.csv"))
    assert M.eligible(Path("2021-12-31.csv")) and not M.eligible(Path("2022-01-03.csv"))
    assert not M.eligible(Path("2016-01-03.csv"))
    assert M.eligible(Path("notes.csv"))            # unknown name: opened, but rows are filtered by timestamp first


def test_spreads_respect_both_period_bounds(tmp_path, opened):
    # A quote window straddling the development start: the 2016-01-03 file is never opened and only minutes from
    # 2016-01-04 00:00 ET are counted. One straddling the end: the 2022-01-01 file is never opened.
    d = write_series(tmp_path / "h", bars=[], quotes={
        "2016-01-03": [("2016-01-04T04:50:00Z", 1, 1.5)],
        "2016-01-04": [(f"2016-01-04T05:{m:02d}:00Z", 100.0, 100.01) for m in range(10)],
        "2021-12-31": [(f"2022-01-01T04:{m:02d}:00Z", 100.0, 100.03) for m in range(50, 60)],
        "2022-01-01": [(f"2022-01-01T05:{m:02d}:00Z", 1, 1.5) for m in range(10)]})
    s = {"dir": d}
    start = M.quotes_spread(s, utc("2016-01-04T04:50:00Z"), utc("2016-01-04T05:10:00Z"))
    assert start["available"] is True and start["minutes"] == 10 and start["median"] == pytest.approx(0.01)
    end = M.quotes_spread(s, utc("2022-01-01T04:50:00Z"), utc("2022-01-01T05:10:00Z"))
    assert end["available"] is True and end["minutes"] == 10 and end["median"] == pytest.approx(0.03)
    assert "2016-01-03.csv" not in opened and "2022-01-01.csv" not in opened
    assert "2016-01-04.csv" in opened and "2021-12-31.csv" in opened
