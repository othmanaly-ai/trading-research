"""Market scan board, research funnel, activity tape and the readiness tracks. READ-ONLY; it runs nothing.

Everything comes from records that already exist. No collector, feed, model call or job framework is added.
- **Scan board:** SPY, QQQ and IWM operational data status (capture, freshness, coverage, evidence) from the monitoring
  store, read through its read-only helper. **No prices are read or shown, and nothing here is a trading signal.**
- **Research funnel:** hypotheses, variants, specifications and evaluation outcomes from research/ STATUS and run
  files. Document-only proposals are listed with their source and marked "status from document".
- **Activity tape:** persisted events only, each with lane, source, event time, recorded time, observation time and
  evidence. Lanes are kept apart: monitoring, operations, dry run, historical research, synthetic (offline drills),
  broker. The same fact from two sources is merged into one event and keeps both provenances.
- **Tracks:** strategy qualification, execution readiness and live readiness are judged separately. Paper mechanics
  can progress without a profitable strategy but never qualifies one; live readiness needs both tracks plus written
  owner authorization.
Unreadable evidence is UNKNOWN or UNAVAILABLE, never FAILED and never "fine".
"""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SYMBOLS = ("SPY", "QQQ", "IWM")
STALE_BAR_S = 180            # the monitor's own stale-gap threshold (report provenance: stale_gap_s 180)
WORKER_STALE_S = 120
LANES = ("monitoring", "operations", "dry run", "historical research", "synthetic (offline drills)", "broker")
TAPE_MAX = 200


def _iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


def _age(ts: str | None, now: datetime) -> int | None:
    try:
        return round((now - datetime.fromisoformat(ts)).total_seconds()) if ts else None
    except (TypeError, ValueError):
        return None


def _report_link(date: str) -> dict:
    return {"label": f"stored monitoring report {date}", "href": f"/api/monitor/report?date={date}"}


def _doc(path: str) -> dict:
    return {"label": path, "href": f"/api/release/evidence?path={path}"}


# ---------------------------------------------------------------- monitoring store (read-only snapshot)

def read_monitoring(open_db=None) -> dict:
    """Bars' newest times (no prices), worker state, the latest finalized report, incidents and events."""
    if open_db is None:
        from trading.monitor.evidence_trace import open_monitor_readonly as open_db
    db = open_db()
    try:
        db.row_factory = __import__("sqlite3").Row
        rows = lambda sql, a=(): [dict(r) for r in db.execute(sql, a)]
        newest = {r["symbol"]: r for r in rows(
            "SELECT symbol, MAX(t_utc) AS newest_bar_utc, MAX(received_utc) AS newest_received_utc "
            "FROM bars WHERE feed = 'iex' GROUP BY symbol")}
        worker = (rows("SELECT state, detail, heartbeat_utc FROM worker") or [{}])[0]
        reports = rows("SELECT session_date, version, status, created_utc, report_json FROM q_reports "
                       "ORDER BY session_date DESC, version DESC LIMIT 12")
        incidents = rows("SELECT id, kind, state, opened_utc, resolved_utc FROM incidents ORDER BY id DESC LIMIT 20")
        events = rows("SELECT id, ts_utc, level, kind, message FROM events ORDER BY id DESC LIMIT 150")
    finally:
        db.close()
    return {"newest": newest, "worker": worker, "reports": reports, "incidents": incidents, "events": events}


def scan_board(mon: dict | None, now: datetime, error: str | None = None) -> dict:
    if mon is None:
        return {"available": False, "note": f"UNKNOWN: monitoring records unreadable ({error})",
                "tiles": [{"symbol": s, "status": "UNKNOWN", "observed_utc": _iso(now)} for s in SYMBOLS]}
    w = mon["worker"]
    w_age = _age(w.get("heartbeat_utc"), now)
    market_closed = str(w.get("state", "")).startswith("market_closed")
    worker_live = w_age is not None and w_age <= WORKER_STALE_S
    latest = next((r for r in mon["reports"] if r["status"] == "finalized"), None)
    rj = json.loads(latest["report_json"]) if latest else {}
    live = (rj.get("evidence") or {}).get("live") or {}
    comp = (rj.get("evidence") or {}).get("sip_comparison") or {}
    ops = (rj.get("evidence") or {}).get("operations") or {}
    sched = ((rj.get("evidence") or {}).get("schedule") or {}).get("scheduled_minutes")
    tiles = []
    for s in SYMBOLS:
        n = mon["newest"].get(s, {})
        bar_age = _age(n.get("newest_received_utc"), now)
        if not worker_live:
            status, why = "UNKNOWN", (f"worker heartbeat {w_age} s old: no current evidence" if w_age is not None
                                      else "no worker heartbeat recorded")
        elif market_closed:
            status, why = "IDLE", "market closed (worker state); no polling"
        elif bar_age is None:
            status, why = "UNKNOWN", "no live bar recorded"
        elif bar_age > STALE_BAR_S:
            status, why = "STALE", f"newest bar received {bar_age} s ago (> {STALE_BAR_S} s)"
        else:
            status, why = "SUCCEEDED", f"newest bar received {bar_age} s ago"
        lv, cp = live.get(s) or {}, comp.get(s) or {}
        cats = cp.get("categories") or {}
        tiles.append({
            "symbol": s, "feed": "iex (live) · sip (delayed comparison)", "status": status, "why": why,
            "observed_utc": _iso(now), "newest_bar_utc": n.get("newest_bar_utc"),
            "newest_received_utc": n.get("newest_received_utc"), "age_s": bar_age,
            "coverage": ({"session_date": latest["session_date"], "report_version": latest["version"],
                          "scheduled_minutes": sched, "received_minutes": lv.get("received_minutes"),
                          "received_on_time": lv.get("received_normal"), "received_by_catch_up": lv.get("received_by_catch_up"),
                          "not_received": lv.get("not_received_minutes"),
                          "not_received_while_sip_had_a_bar": lv.get("not_received_while_sip_had_a_bar"),
                          "unresolved_anomalies": cats.get("unresolved anomaly"),
                          "structural_defects": cats.get("structural defect")} if latest else None),
            "evidence": [_report_link(latest["session_date"])] if latest else [],
        })
    return {"available": True, "worker": {"state": w.get("state"), "heartbeat_utc": w.get("heartbeat_utc"),
                                          "heartbeat_age_s": w_age, "detail": w.get("detail")},
            "latest_report": ({"session_date": latest["session_date"], "version": latest["version"],
                               "finalized_utc": latest["created_utc"], "downtime_minutes": ops.get("downtime_minutes"),
                               "request_failures": ops.get("request_failures")} if latest else None),
            "tiles": tiles,
            "note": "Operational data status only. No prices are shown and nothing here is a trading signal; "
                    "monitoring data is not a strategy input."}


# ---------------------------------------------------------------- research funnel (research/ records)

STAGES = ["proposed", "specification approved and locked", "development evaluated", "validation (held out)",
          "final (held out)", "approved active strategy", "shadow observation"]
# Proposals that exist only as documents (no machine-readable status file). Status quoted from the document.
DOC_PROPOSALS = [
    ("H4_intraday_continuation", "H4 intraday continuation", "NOT SUPPORTED by the primary papers (review 2026-11-11)",
     "research/candidates/REVIEW_2026-11-11_pre_holiday.md"),
    ("002_candidate_B", "Gap-down reversal (candidate B for experiment 002)", "NOT SELECTED by the owner (2026-11-04)",
     "research/NEXT_HYPOTHESES.md"),
    ("2026_11_12_option_1", "Sector-ETF intraday relative strength", "PROPOSED, not evaluated; decision R3 open",
     "research/candidates/HYPOTHESES_2026-11-12.md"),
    ("2026_11_12_option_2", "SPY overnight return (scope change)", "PROPOSED, not evaluated; decision R3 open",
     "research/candidates/HYPOTHESES_2026-11-12.md"),
]


def _csv(path: Path) -> list[dict]:
    try:
        with path.open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def research_funnel(root: Path = ROOT) -> dict:
    items = []
    for d in sorted((root / "research").glob("0*_*")):
        st_path = d / "STATUS.json"
        try:
            st = json.loads(st_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            items.append({"id": d.name, "kind": "experiment", "stage": "proposed", "outcome": "UNKNOWN: STATUS.json unreadable",
                          "source": f"research/{d.name}/STATUS.json"})
            continue
        variants = _csv(d / "variants.csv") or _csv(d / "experiment_runs.csv")
        attempts = _csv(d / "experiment_attempts.csv")
        failed = st.get("failed_rules") or []
        items.append({
            "id": st.get("experiment_id", d.name), "kind": "experiment", "title": d.name.replace("_", " "),
            "spec": f"v{st.get('spec_version')} (sha {st.get('spec_sha256')})",
            "stage": st.get("stage") if st.get("stage") in STAGES else "development evaluated",
            "outcome": ("FAILED development rules: " + ", ".join(failed)) if failed else st.get("status"),
            "passed_rules": st.get("passed_rules") or [], "variants_evaluated": len(variants),
            "variant_ids": sorted({v.get("variant_id") for v in variants if v.get("variant_id")}),
            "attempts_logged": len(attempts), "refused_attempts": sum(1 for a in attempts if a.get("status") == "refused"),
            "validation": st.get("validation_data"), "final": st.get("final_data"), "decided_utc": st.get("decided_utc"),
            "status": st.get("status"), "source": f"research/{d.name}/STATUS.json",
            "evidence": [_doc("research/FAILURE_COMPARISON_001_002.md")]})
    for d in sorted((root / "research" / "candidates").glob("*/STATUS.json")):
        try:
            st = json.loads(d.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items.append({"id": st.get("candidate_id", d.parent.name), "kind": "candidate", "title": st.get("title"),
                      "stage": "proposed", "outcome": st.get("state"),
                      "performance_evaluated": st.get("performance_evaluated"), "decided_utc": st.get("decided_utc"),
                      "status": st.get("status"), "source": f"research/candidates/{d.parent.name}/STATUS.json",
                      "evidence": []})
    from trading.dashboard.release_checklist import evidence_paths       # links only through the existing allowlist
    allowed = evidence_paths()
    for iid, title, status, src in DOC_PROPOSALS:
        items.append({"id": iid, "kind": "proposal (document)", "title": title, "stage": "proposed",
                      "outcome": status, "status": "status from document", "source": src,
                      "evidence": [_doc(src)] if src in allowed else []})
    for it in items:
        it["evidence"] = [e for e in it.get("evidence", []) if e["href"].split("path=")[-1] in allowed]
    reached = {s: 0 for s in STAGES}
    order = {s: i for i, s in enumerate(STAGES)}
    for it in items:
        for s in STAGES[: order.get(it["stage"], 0) + 1]:
            reached[s] += 1
    approved = _approved(root)
    reached["approved active strategy"] = len(approved)
    return {"stages": [{"stage": s, "reached": reached[s]} for s in STAGES], "items": items,
            "variants_evaluated_total": sum(i.get("variants_evaluated", 0) for i in items),
            "held_out_used": any(str(i.get("validation", "")).startswith("retrieved") for i in items),
            "approved_strategies": approved,
            "note": "Every variant tried counts: testing many variants and keeping the best is how luck looks like skill. "
                    "Validation and final data have never been retrieved."}


def _approved(root: Path) -> list:
    try:
        return list(json.loads((root / "config" / "approved_strategies.json").read_text(encoding="utf-8")).get("approved") or [])
    except (OSError, ValueError):
        return []


# ---------------------------------------------------------------- activity tape (persisted events only)

_REPORT_MSG = re.compile(r"(\d{4}-\d{2}-\d{2}): report version (\d+) stored")


def activity_tape(mon: dict | None, traces: list[dict], ops: dict | None, root: Path, now: datetime,
                  mon_error: str | None = None) -> dict:
    obs = _iso(now)
    tape: dict[str, dict] = {}

    def add(eid, lane, source, kind, summary, event_utc, recorded_utc=None, evidence=()):
        if eid in tape:                                       # the same fact from another source: merge provenance
            if source not in tape[eid]["sources"]:
                tape[eid]["sources"].append(source)
            return
        tape[eid] = {"id": eid, "lane": lane, "sources": [source], "kind": kind, "summary": summary,
                     "event_utc": event_utc, "recorded_utc": recorded_utc or event_utc, "observed_utc": obs,
                     "evidence": list(evidence)}
    unavailable = []
    if mon is None:
        unavailable.append({"lane": "monitoring", "status": "UNKNOWN", "why": f"monitoring records unreadable ({mon_error})"})
    else:
        for r in mon["reports"]:
            add(f"report:{r['session_date']}:v{r['version']}", "monitoring", "monitoring reports table",
                f"report {r['status']}", f"Monitoring report {r['session_date']} v{r['version']} stored ({r['status']})",
                r["created_utc"], evidence=[_report_link(r["session_date"])])
        for e in mon["events"]:
            m = _REPORT_MSG.match(e["message"] or "")
            if m:
                add(f"report:{m[1]}:v{m[2]}", "monitoring", "monitoring events table", "report", e["message"], e["ts_utc"],
                    evidence=[_report_link(m[1])])
                continue
            if e["kind"] == "state":                          # frequent worker state notes: kept out of the tape
                continue
            lane = "operations" if e["kind"] in ("server", "supervisor", "lifecycle", "incident") else "monitoring"
            add(f"monitor_event:{e['id']}", lane, "monitoring events table", e["kind"], e["message"], e["ts_utc"])
        for i in mon["incidents"]:
            add(f"incident:{i['id']}:opened", "operations", "incidents table", "incident opened",
                f"Incident #{i['id']} {i['kind']} opened", i["opened_utc"])
            if i.get("resolved_utc"):
                add(f"incident:{i['id']}:resolved", "operations", "incidents table", "incident resolved",
                    f"Incident #{i['id']} {i['kind']} resolved", i["resolved_utc"])
    for t in traces:
        add(f"trace:{t['run_id']}", "operations", "evidence-trace records (desk store)", f"evidence trace {t['status']}",
            f"Evidence trace for {t['session_date']}: {t['status']}", t.get("finished_utc") or t.get("created_utc"),
            evidence=[_report_link(t["session_date"])])
    if not ops or ops.get("records_visible") is False or not ops.get("available", True):
        unavailable.append({"lane": "dry run", "status": "UNKNOWN",
                            "why": "UNAVAILABLE: " + str((ops or {}).get("note") or "dry-run records not readable")})
    else:
        for r in ops.get("recent_reports") or []:
            add(f"dry_run:{r['session_date']}:v{r['version']}", "dry run", "dry-run reports",
                f"session {r['classification']}", f"Dry-run session {r['session_date']}: {r['classification']}",
                r["created_utc"])
    for d in sorted((root / "research").glob("0*_*")):
        for f, src in ((d / "experiment_attempts.csv", "experiment attempts log"), (d / "experiment_runs.csv", "experiment runs log")):
            for i, row in enumerate(_csv(f)):
                add(f"research:{d.name}:{f.stem}:{i}", "historical research", src,
                    f"{row.get('period')} {row.get('status')}",
                    f"{d.name} {row.get('configuration') or row.get('variant_id')}: {row.get('status')} "
                    f"({row.get('detail') or ''})".strip(), row.get("timestamp_utc"))
    for name, label in (("crash_drills.json", "fake-broker crash drills"), ("paper_sim_drills.json", "adapter drills over a simulated API")):
        try:
            js = json.loads((root / "results" / "execution_lab" / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            unavailable.append({"lane": "synthetic (offline drills)", "status": "UNKNOWN", "why": f"{name} not readable"})
            continue
        add(f"drills:{name}:{js.get('recorded_utc')}", "synthetic (offline drills)", f"results/execution_lab/{name}",
            "SIMULATION", f"{label}: {'all passed' if js.get('passed') else 'NOT all passed'} ({len(js.get('drills') or [])} drills)",
            js.get("recorded_utc"))
    broker_note = ("No paper or live orders exist: the supervised paper session has never run. Read-only broker exposure "
                   "checks appear inside dry-run reports (lane 'dry run').")
    events = sorted(tape.values(), key=lambda e: (e["event_utc"] or "", e["id"]), reverse=True)[:TAPE_MAX]
    return {"events": events, "lanes": LANES, "unavailable": unavailable, "broker": broker_note,
            "max_events": TAPE_MAX, "observed_utc": obs}


# ---------------------------------------------------------------- the three readiness tracks

def tracks(release: dict) -> dict:
    cats = {c["id"]: c for c in release.get("categories", [])}

    def track(ids, name, meaning):
        its = [i for cid in ids for i in (cats.get(cid) or {}).get("items", [])]
        met = bool(its) and all(i["status"] == "VERIFIED" for i in its)
        return {"name": name, "meaning": meaning, "verdict": "MET" if met else "NOT MET",
                "items": [{"id": i["id"], "requirement": i["requirement"], "status": i["status"], "label": i["label"],
                           "decision": i.get("decision")} for i in its]}
    strat = track(["strategy"], "Strategy qualification", "Is there tested evidence of an edge after costs?")
    exe = track(["operational", "execution"], "Execution readiness",
                "Do the operations and the order mechanics work and recover? Paper mechanics can progress without a "
                "profitable strategy, but they never qualify one.")
    auth = track(["authorization"], "Owner authorization", "What has the owner approved in writing?")
    live = track(["live"], "Live boundary", "What a separately reviewed live release would require")
    live_ready = all(t["verdict"] == "MET" for t in (strat, exe, auth, live))
    return {"strategy": strat, "execution": exe, "authorization": auth, "live": live,
            "live_readiness": "READY FOR A SEPARATE LIVE REVIEW" if live_ready else
            "NOT READY: live needs strategy qualification AND execution readiness AND explicit owner authorization",
            "strategy_status": release.get("strategy")}


# ---------------------------------------------------------------- one payload for the view

def build(mon, mon_error, traces, ops, release, now, root: Path = ROOT) -> dict:
    return {"label": "Scan board · research funnel · activity tape · readiness tracks · read-only · from stored records",
            "generated_utc": _iso(now), "scan": scan_board(mon, now, mon_error), "funnel": research_funnel(root),
            "tape": activity_tape(mon, traces, ops, root, now, mon_error), "tracks": tracks(release)}


def collect(now: datetime | None = None) -> dict:
    from trading.dashboard import release_checklist as R
    from trading.monitor import evidence_trace as et
    now = now or datetime.now(timezone.utc)
    try:
        mon, err = read_monitoring(), None
    except Exception as exc:                                  # unreadable -> UNKNOWN, never a pass
        mon, err = None, type(exc).__name__
    try:
        traces = et.recent_runs()
    except Exception:
        traces = []
    try:
        from trading.operations import snapshot
        ops = snapshot.collect(now)
    except Exception as exc:
        ops = {"records_visible": False, "note": f"unreadable: {type(exc).__name__}"}
    return build(mon, err, traces, ops, R.collect(), now)
