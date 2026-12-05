"""Scan board, research funnel, activity tape and readiness tracks (trading/dashboard/tracks.py, /api/desk-tracks).
SYNTHETIC fixtures (a fake monitoring snapshot, a temporary research folder, a minimal release payload) plus read-only
reads of the repository's research/ records. No real store is written; no broker, feed or model is touched."""

import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from trading.dashboard import tracks as T

NOW = datetime(2030, 6, 3, 15, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


def iso(d):
    return d.isoformat(timespec="seconds")


def mon(worker_state="running", hb_age=5, bar_age=30, report=True):
    rj = {"evidence": {"schedule": {"scheduled_minutes": 390},
                       "live": {s: {"received_minutes": 390, "received_normal": 389, "received_by_catch_up": 1,
                                    "not_received_minutes": 0, "not_received_while_sip_had_a_bar": 0} for s in T.SYMBOLS},
                       "sip_comparison": {s: {"categories": {"unresolved anomaly": 0, "structural defect": 0}} for s in T.SYMBOLS},
                       "operations": {"downtime_minutes": 0, "request_failures": 0}}}
    return {"newest": {s: {"newest_bar_utc": iso(NOW - timedelta(seconds=bar_age + 30)),
                           "newest_received_utc": iso(NOW - timedelta(seconds=bar_age))} for s in T.SYMBOLS},
            "worker": {"state": worker_state, "detail": "x", "heartbeat_utc": iso(NOW - timedelta(seconds=hb_age))},
            "reports": [{"session_date": "2030-06-02", "version": 1, "status": "finalized", "created_utc": iso(NOW - timedelta(hours=18)),
                         "report_json": json.dumps(rj)}] if report else [],
            "incidents": [{"id": 3, "kind": "worker_stale", "state": "resolved", "opened_utc": iso(NOW - timedelta(hours=2)),
                           "resolved_utc": iso(NOW - timedelta(hours=1))}],
            "events": [{"id": 9, "ts_utc": iso(NOW - timedelta(hours=18)), "level": "info", "kind": "quality-report",
                        "message": "2030-06-02: report version 1 stored (finalized)"},
                       {"id": 8, "ts_utc": iso(NOW - timedelta(hours=19)), "level": "info", "kind": "state", "message": "running"},
                       {"id": 7, "ts_utc": iso(NOW - timedelta(hours=20)), "level": "info", "kind": "server",
                        "message": "city server started (pid 1, port 8765)"}]}


RELEASE = {"strategy": "NO APPROVED ACTIVE STRATEGY", "categories": [
    {"id": "operational", "items": [{"id": "OP1", "requirement": "dry run", "status": "VERIFIED", "label": "x"}]},
    {"id": "execution", "items": [{"id": "EX1", "requirement": "core", "status": "VERIFIED", "label": "x"}]},
    {"id": "strategy", "items": [{"id": "ST1", "requirement": "strategy", "status": "MISSING", "label": "x"}]},
    {"id": "authorization", "items": [{"id": "AU2", "requirement": "auth", "status": "OWNER_DECISION", "label": "x"}]},
    {"id": "live", "items": [{"id": "LV2", "requirement": "live", "status": "MISSING", "label": "x"}]}]}


# ---------------------------------------------------------------- scan board

def test_scan_board_states_follow_the_records_and_show_no_prices():
    ok = T.scan_board(mon(), NOW)
    assert [t["symbol"] for t in ok["tiles"]] == ["SPY", "QQQ", "IWM"] and {t["status"] for t in ok["tiles"]} == {"SUCCEEDED"}
    assert ok["tiles"][0]["coverage"]["received_by_catch_up"] == 1 and ok["tiles"][0]["evidence"][0]["href"].endswith("2030-06-02")
    assert {t["status"] for t in T.scan_board(mon(bar_age=T.STALE_BAR_S + 1), NOW)["tiles"]} == {"STALE"}
    assert {t["status"] for t in T.scan_board(mon(worker_state="market_closed: x"), NOW)["tiles"]} == {"IDLE"}
    assert {t["status"] for t in T.scan_board(mon(hb_age=T.WORKER_STALE_S + 1), NOW)["tiles"]} == {"UNKNOWN"}
    for t in ok["tiles"]:                                        # operational status only: no price fields at all
        assert not set(t) & {"price", "c", "o", "h", "l", "close", "open", "high", "low", "vw"}
        assert t["observed_utc"] == iso(NOW)
    assert "nothing here is a trading signal" in ok["note"]


def test_unreadable_monitoring_is_unknown_never_a_pass():
    s = T.scan_board(None, NOW, "FileNotFoundError")
    assert s["available"] is False and {t["status"] for t in s["tiles"]} == {"UNKNOWN"}
    tape = T.activity_tape(None, [], None, ROOT, NOW, "FileNotFoundError")
    assert {u["lane"] for u in tape["unavailable"]} >= {"monitoring", "dry run"}
    assert all(u["status"] == "UNKNOWN" for u in tape["unavailable"])


# ---------------------------------------------------------------- research funnel

def test_funnel_counts_the_real_research_records_and_stays_monotonic():
    f = T.research_funnel(ROOT)
    reached = [s["reached"] for s in f["stages"]]
    assert reached == sorted(reached, reverse=True)                 # a funnel only narrows
    ex = {i["id"]: i for i in f["items"] if i["kind"] == "experiment"}
    assert ex["001-fd13f1fdef"]["variants_evaluated"] == 1 and ex["002-895a4f9c5d"]["variants_evaluated"] == 4
    assert all(ex[k]["outcome"].startswith("FAILED") for k in ("001-fd13f1fdef", "002-895a4f9c5d"))
    assert ex["003_spy_prior_day_decline"]["stage"] == "specification approved and locked"   # not evaluated
    assert f["held_out_used"] is False and f["stages"][3]["reached"] == 0            # validation never reached
    approved = json.loads((ROOT / "config" / "approved_strategies.json").read_text(encoding="utf-8")).get("approved") or []
    assert f["stages"][5]["reached"] == len(approved)
    docs = [i for i in f["items"] if i["kind"] == "proposal (document)"]
    assert docs and all(i["status"] == "status from document" for i in docs)
    from trading.dashboard.release_checklist import evidence_paths
    assert all(e["href"].split("path=")[-1] in evidence_paths() for i in f["items"] for e in i["evidence"])


def test_unreadable_experiment_status_is_unknown(tmp_path):
    (tmp_path / "research" / "003_x").mkdir(parents=True)
    (tmp_path / "research" / "003_x" / "STATUS.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "research" / "candidates").mkdir()
    (tmp_path / "config").mkdir()
    f = T.research_funnel(tmp_path)
    assert any(i["id"] == "003_x" and i["outcome"].startswith("UNKNOWN") for i in f["items"])


# ---------------------------------------------------------------- activity tape

def test_tape_deduplicates_keeps_provenance_and_separates_lanes(tmp_path):
    ops = {"records_visible": True, "available": True, "recent_reports": [
        {"session_date": "2030-06-02", "version": 1, "classification": "PASS", "created_utc": iso(NOW - timedelta(hours=18))}]}
    traces = [{"run_id": "evidence_trace:2030-06-02@x", "session_date": "2030-06-02", "status": "COMPLETED",
               "created_utc": iso(NOW - timedelta(hours=17)), "finished_utc": iso(NOW - timedelta(hours=17))}]
    tape = T.activity_tape(mon(), traces, ops, tmp_path, NOW)
    ids = [e["id"] for e in tape["events"]]
    assert len(ids) == len(set(ids))
    rep = next(e for e in tape["events"] if e["id"] == "report:2030-06-02:v1")
    assert rep["sources"] == ["monitoring reports table", "monitoring events table"]     # one event, two provenances
    assert not any(e["kind"] == "state" for e in tape["events"])                          # noise kept out
    lanes = {e["id"].split(":")[0]: e["lane"] for e in tape["events"]}
    assert lanes["dry_run"] == "dry run" and lanes["trace"] == "operations" and lanes["incident"] == "operations"
    assert {e["lane"] for e in tape["events"]} <= set(T.LANES)
    for e in tape["events"]:
        assert e["event_utc"] and e["recorded_utc"] and e["observed_utc"] == iso(NOW)
    assert any(u["lane"] == "synthetic (offline drills)" for u in tape["unavailable"])    # missing drill files: UNKNOWN
    assert "No paper or live orders exist" in tape["broker"]
    again = T.activity_tape(mon(), traces, ops, tmp_path, NOW)
    assert [e["id"] for e in again["events"]] == ids                                     # stable ids


def test_tape_reads_the_real_research_logs_and_drill_results_as_their_own_lanes():
    tape = T.activity_tape(None, [], None, ROOT, NOW, "skipped")
    research = [e for e in tape["events"] if e["lane"] == "historical research"]
    assert research and all(e["sources"][0].startswith("experiment") for e in research)
    drills = [e for e in tape["events"] if e["lane"] == "synthetic (offline drills)"]
    for e in drills:
        assert e["kind"] == "SIMULATION"
    assert len(tape["events"]) <= T.TAPE_MAX


# ---------------------------------------------------------------- separate readiness tracks

def test_execution_progress_never_qualifies_a_strategy_and_live_needs_all_tracks():
    tr = T.tracks(RELEASE)
    assert tr["execution"]["verdict"] == "MET" and tr["strategy"]["verdict"] == "NOT MET"
    assert tr["live_readiness"].startswith("NOT READY") and "AND explicit owner authorization" in tr["live_readiness"]
    assert "never qualify one" in tr["execution"]["meaning"]
    all_met = {"strategy": "x", "categories": [{"id": c["id"], "items": [dict(i, status="VERIFIED") for i in c["items"]]}
                                               for c in RELEASE["categories"]]}
    assert T.tracks(all_met)["live_readiness"].startswith("READY FOR A SEPARATE LIVE REVIEW")


def test_module_is_read_only_and_isolated():
    src = Path(T.__file__).read_text(encoding="utf-8")
    for bad in ("paper_adapter", "alpaca_client", "monitor.sqlite", "data/monitoring", "write_text", "subprocess",
                "requests", "urllib", "anthropic", "INSERT", "UPDATE ", "DELETE"):
        assert bad not in src, bad


def test_api_serves_the_payload(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_OPS_DIR", str(tmp_path / "ops"))
    from trading.dashboard.server import DEFAULT_CONFIG, create_server
    import threading
    httpd, ctrl, stop = create_server(DEFAULT_CONFIG, 0, 3600, run_jobs=False, supervise_monitor=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/api/desk-tracks", timeout=120) as r:
            api = json.loads(r.read())
    finally:
        stop.set(); httpd.shutdown(); httpd.server_close()
    assert set(api) >= {"scan", "funnel", "tape", "tracks"} and len(api["scan"]["tiles"]) == 3
    from trading.dashboard.release_checklist import collect as release
    assert api["tracks"]["strategy_status"] == release()["strategy"]          # the same record the checklist reads
