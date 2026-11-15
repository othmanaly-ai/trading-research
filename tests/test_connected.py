"""Connected desk (trading/dashboard/connected.py, /api/connected). SYNTHETIC fixtures only: the desk's synthetic inputs,
an evidence-trace run over a fixture monitoring session, a minimal release payload, and one fake-broker scenario.
No real store, broker or provider is touched."""

import json
import urllib.request
from datetime import timedelta
from pathlib import Path

import pytest

from tests.test_desk import NOW, base_inputs
from tests.test_evidence_trace import DATE, make_session
from trading.dashboard import connected as C
from trading.dashboard import desk
from trading.execution_lab import scenarios as X
from trading.jobs import JobStore
from trading.monitor import evidence_trace as et

RELEASE = {"release": "NOT A RELEASE CANDIDATE", "strategy": "NO APPROVED ACTIVE STRATEGY", "categories": [
    {"id": "execution", "items": [
        {"id": "EX1", "status": "VERIFIED", "label": "Implemented and verified", "scope": "offline", "evidence": []},
        {"id": "EX7", "status": "VERIFIED", "label": "Implemented and verified", "scope": "offline", "evidence": []},
        {"id": "EX13", "status": "IMPLEMENTED_UNVERIFIED", "label": "Implemented but unverified", "scope": "never run",
         "evidence": []}]},
    {"id": "authorization", "items": [
        {"id": "AU2", "status": "OWNER_DECISION", "label": "Awaiting an owner decision", "scope": "no authorization",
         "evidence": []}]}]}


def build(inp=None, now=NOW, sim="s04", release=RELEASE):
    return C.build(desk.build_desk(inp if inp is not None else base_inputs(), now), release,
                   X.run(sim) if sim else None, now)


def nodes(d):
    return {n["id"]: n for n in d["nodes"]}


@pytest.fixture
def traces(tmp_path, monkeypatch):
    """Two evidence-trace runs of one fixture session: the first computes, the second reuses unchanged results."""
    clock = make_session()
    dbp = tmp_path / "desk.sqlite"
    js = JobStore(dbp)
    t1 = clock()
    first = et.run_trace(DATE, desk=js, now=t1, source="fixture")
    second = et.run_trace(DATE, desk=js, now=t1 + timedelta(minutes=5), source="fixture")
    js.close()
    monkeypatch.setattr(et, "DESK_DB", dbp)
    return dbp, first, second


# ---------------------------------------------------------------- one payload: graph, city, table, API agree

def test_city_graph_and_table_come_from_one_consistent_payload():
    d = build()
    ns = nodes(d)
    assert [x["id"] for x in d["departments"]] == ["data", "research", "review", "risk", "execution", "reconciliation",
                                                   "operations", "archive"]
    assert len(d["nodes"]) <= d["limits"]["max_nodes"] and len(d["events"]) <= d["limits"]["max_events"]
    assert len(ns) == len(d["nodes"])                                          # stable, unique ids
    for dep in d["departments"]:
        assert dep["node_ids"] and all(ns[i]["dept"] == dep["id"] for i in dep["node_ids"])
        assert sum(v for k, v in dep["counts"].items() if k != "BLOCKED BY UPSTREAM") == len(dep["node_ids"])
    for e in d["edges"]:
        assert e["from"] in ns and e["to"] in ns and e["kind"] in C.EDGE_KINDS and e["basis"] in C.BASES
    assert {n["dept"] for n in d["nodes"]} <= {x["id"] for x in d["departments"]} | {"command"}
    for n in d["nodes"]:                                                         # every node is explainable
        for k in ("represents", "implementation", "actor", "state", "label", "freshness", "inputs", "outputs",
                  "blocked_by", "downstream"):
            assert k in n, (n["id"], k)
    json.dumps(d)                                                               # plain JSON
    assert d["strategy"] == "NO APPROVED ACTIVE STRATEGY" and ns["spec_active"]["state"] == "NOT IMPLEMENTED"


def test_the_eight_responsibilities_map_to_existing_code_or_say_not_implemented():
    ns = nodes(build())
    assert ns["ro_reconciliation"]["dept"] == "reconciliation" and "UNVERIFIED at the broker" in ns["ro_reconciliation"]["result"]
    assert ns["rl_review"]["dept"] == "review" and ns["ma_independent_review"]["state"] == "DISABLED"
    assert ns["ro_order_gate"]["dept"] == "execution" and ns["ex_paper"]["blocked_by"]
    assert ns["op_gate"]["implementation"] == "NOT IMPLEMENTED"
    assert ns["ma_independent_review"]["actor"].startswith("optional model-assisted role")


# ---------------------------------------------------------------- missing, stale, unavailable, restarted

def test_missing_evidence_is_unknown_and_has_no_recorded_edges_or_events():
    d = build({"errors": ["monitor: FileNotFoundError"]})
    ns = nodes(d)
    assert ns["ds_monitor"]["state"] == "UNKNOWN" and ns["op_health"]["state"] == "UNKNOWN"
    assert ns["rep_daily"]["state"] == "UNKNOWN" and d["trace"] is None and d["events"] == []
    assert all(e["basis"] == "declared in code" for e in d["edges"] if e["from"] == "ds_monitor")
    assert all(n["label"] != "FAILED" for n in d["nodes"] if n["id"] in ("ds_monitor", "op_health", "rep_daily"))


def test_stale_health_is_labelled_stale_with_its_observation_time():
    later = NOW + timedelta(seconds=desk.READINESS_STALE_S + 1)
    ns = nodes(build(now=later))
    assert ns["op_health"]["label"] == "STALE" and NOW.isoformat() in ns["op_health"]["freshness"]
    assert ns["op_supervision"]["label"] == "STALE"


def test_unavailable_or_restarted_services_are_unknown_not_failed():
    ops = {**base_inputs()["operations"], "records_visible": False, "note": "records NOT VISIBLE from this process"}
    stopped = {"pid": 9, "started_utc": NOW.isoformat(), "last_alive_utc": NOW.isoformat(), "stopped_utc": NOW.isoformat()}
    ns = nodes(build(base_inputs(operations=ops, server_run=stopped)))
    assert ns["op_dry_run"]["state"] == "UNKNOWN" and ns["rc_dry_run_exposure"]["state"] == "UNKNOWN"
    assert ns["rc_dry_run_exposure"]["blocker"].startswith("UNAVAILABLE")
    assert ns["op_supervision"]["state"] == "UNKNOWN" and "recorded a stop" in ns["op_supervision"]["blocker"]


# ---------------------------------------------------------------- upstream failure blocks downstream

def test_upstream_failure_shows_downstream_blocking_without_rewriting_states():
    inp = base_inputs(readiness={"heartbeat": {"status": "FAIL", "summary": "no heartbeat", "checked_utc": NOW.isoformat()},
                                 "latest_data": {"status": "PASS", "summary": "ok", "checked_utc": NOW.isoformat()}})
    d = build(inp)
    ns = nodes(d)
    assert ns["op_health"]["state"] == "FAILED"
    assert "op_health" in ns["op_dry_run"]["blocked_by"] and ns["op_dry_run"]["state"] == "RUNNING"   # own state kept
    assert next(x for x in d["departments"] if x["id"] == "operations")["headline"] == "FAILED"


# ---------------------------------------------------------------- the record trace: computed versus reused

def test_trace_shows_computed_and_reused_results_and_animates_each_record_once(traces):
    dbp, first, second = traces
    runs = et.recent_runs(dbp)
    newest = runs[0]
    d = C.build(desk.build_desk(base_inputs(trace=newest, trace_runs=runs, finalized_sessions=[DATE]), NOW), RELEASE,
                X.run("s04"), NOW)
    steps = d["trace"]["steps"]
    assert [s["step"] for s in steps] == ["capture_inventory", "structural_validation", "iex_sip_comparison",
                                          "revision_tracking", "reliability_assessment", "report_finalization"]
    assert {s["status"] for s in steps} <= {"SUCCEEDED", "REUSED"}
    reused = [s for s in steps if s["status"] == "REUSED"]
    assert reused and all(s["reused_from"] for s in reused)                    # reuse names the original record
    ids = [e["id"] for e in d["events"]]
    assert len(ids) == len(set(ids)) and all(i.startswith(newest["run_id"]) for i in ids)
    again = C.build(desk.build_desk(base_inputs(trace=newest, trace_runs=runs, finalized_sessions=[DATE]), NOW), RELEASE,
                    X.run("s04"), NOW)
    assert [e["id"] for e in again["events"]] == ids                            # stable ids: nothing replays as new
    trace_edges = [e for e in d["edges"] if e["from"] == "ds_monitor"]
    assert trace_edges and all(e["basis"] == "runtime record" for e in trace_edges)


def test_monitoring_evidence_never_reaches_a_strategy_or_research_input():
    d = build()
    reach, frontier = set(), ["ds_monitor"]
    while frontier:
        cur = frontier.pop()
        for e in d["edges"]:
            if e["from"] == cur and e["to"] not in reach:
                reach.add(e["to"])
                frontier.append(e["to"])
    assert not any(n.startswith(("spec_", "rl_")) for n in reach), reach


# ---------------------------------------------------------------- the simulated execution sequence

def test_the_execution_sequence_is_unmistakably_simulated_and_deduplicated():
    d = build(sim="s04")
    s, ns = d["simulation"], nodes(d)
    assert s["label"].startswith("SIMULATION") and ns["sim_orders"]["simulation"] is True
    kinds = [e["kind"] for e in s["events"]]
    for k in ("intent_created", "validated", "submit_requested", "broker_ack", "fill", "reconciliation_complete"):
        assert k in kinds
    assert [e["seq"] for e in s["events"]] == sorted(e["seq"] for e in s["events"])     # the ledger's own order
    assert s["duplicates_suppressed"] >= 1 and ns["sim_orders"]["duplicates_suppressed"] == s["duplicates_suppressed"]
    assert all(e["qty_exact"] is None or isinstance(e["qty_exact"], str) for e in s["events"])
    assert ns["sim_recon"]["state"] == "SUCCEEDED" and "SIMULATION" in ns["sim_recon"]["data_mode"]


def test_module_is_read_only_and_isolated():
    src = Path(C.__file__).read_text(encoding="utf-8")
    for bad in ("paper_adapter", "alpaca_client", "execute(", "open(", "write_text", "subprocess", "requests", "urllib"):
        assert bad not in src, bad


def test_api_connected_serves_the_same_model(traces, tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_OPS_DIR", str(tmp_path / "ops"))
    from trading.dashboard.server import DEFAULT_CONFIG, create_server
    import threading
    httpd, ctrl, stop = create_server(DEFAULT_CONFIG, 0, 3600, run_jobs=False, supervise_monitor=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/connected?scenario=s04", timeout=120) as r:
            api = json.loads(r.read())
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/connected?scenario=../../etc", timeout=120) as r:
            fallback = json.loads(r.read())
    finally:
        stop.set(); httpd.shutdown(); httpd.server_close()
    assert api["simulation"]["id"] == "s04" and fallback["simulation"]["id"] == C.DEFAULT_SCENARIO
    assert [x["id"] for x in api["departments"]] == [x["id"] for x in build()["departments"]]
    assert api["strategy"] == "NO APPROVED ACTIVE STRATEGY"
