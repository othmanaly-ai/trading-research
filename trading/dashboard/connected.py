"""Connected desk: one record-backed graph of the desk's eight responsibilities. READ-ONLY; it runs nothing.

It COMPOSES existing authoritative views instead of re-deriving them:
- the research desk (`desk.collect`): task states, observation times, blockers, the stored evidence trace;
- the release checklist (`release_checklist.collect`): execution, reconciliation and owner-decision statuses;
- one execution-lab scenario (`scenarios.run`): a SYNTHETIC order lifecycle computed in memory (simulation only).
So the city, the graph, the table and the API all come from one payload.

Rules:
- **Stable ids and a bounded size:** about 60 nodes. Repeated events are aggregated per edge, never one node per event.
- **Edge kinds:** `required` (cannot proceed without), `consumes` (data read), `produces` (output written),
  `evidence` (historical record supporting a status), `proposed` (not built or never run).
- **Edge basis:** `runtime record` (a stored record shows it happened) or `declared in code` (the code path exists; no
  record yet). Graphify source-code relations are not used here.
- **Status:** a state from the desk's set, plus STALE when the evidence is older than its freshness limit. Unreadable
  records are UNKNOWN or UNAVAILABLE, never FAILED. Every node carries its observation time, or "never observed".
- **`blocked_by`:** lists required or consumed upstream nodes that are not in a good state. The node's own recorded
  state is never overwritten.
- **Events** for animation are recorded transitions only (evidence-trace steps, finalized reports, incidents). Each
  has a stable id, so the browser animates an edge once per new id and never replays history on load.
- **Monitoring data is operational evidence, not a strategy input.** No edge leads from it to a specification (a test
  enforces this).
- **NO APPROVED ACTIVE STRATEGY** is shown until the owner approves one in config/approved_strategies.json.
"""

from __future__ import annotations

from datetime import datetime, timezone

EDGE_KINDS = ("required", "consumes", "produces", "evidence", "proposed")
BASES = ("runtime record", "declared in code")
GOOD = {"SUCCEEDED", "REUSED", "RUNNING", "IDLE", "CLOSED"}
DEPARTMENTS = [
    ("data", "Data", "Collection, freshness, structural validation, missing-data classes, revisions, IEX/SIP comparison"),
    ("research", "Research", "Specifications, chronological replay, cost assumptions, baselines, evaluation"),
    ("review", "Critical review", "Failure reviews, the release checklist and owner decisions; optional model review (disabled)"),
    ("risk", "Risk", "Sizing, exposure and loss limits (simulation-tested), the dry-run entry gate"),
    ("execution", "Execution", "Execution core, order guard, paper transport and supervised runner, synthetic simulation"),
    ("reconciliation", "Reconciliation", "Ledger versus broker: orders, fills, positions, cash; dry-run exposure evidence"),
    ("operations", "Operations", "Server and worker health, start-up, incidents, dry run and acceptance, reliability"),
    ("archive", "Evidence archive", "Specifications, locks, journals, finalized reports, provenance"),
]
# desk task id -> responsibility (anything not listed keeps its desk department)
HOME = {"rl_review": "review", "ma_independent_review": "review", "ro_order_gate": "execution",
        "ro_reconciliation": "reconciliation"}
TRACE_STEP_TASK = {"capture_inventory": "dc_inventory", "structural_validation": "dc_structural",
                   "iex_sip_comparison": "dc_iex_sip", "revision_tracking": "dc_revisions",
                   "reliability_assessment": "op_reliability", "report_finalization": "ea_reports"}
DEFAULT_SCENARIO = "s04"
LIFECYCLE = ("intent_created", "validated", "blocked", "submit_requested", "submit_outcome_unknown", "broker_ack",
             "broker_reject", "fill", "cancel_requested", "broker_cancelled", "reconciliation",
             "reconciliation_complete", "reconciliation_incomplete", "emergency_stop")


def _actor(kind: str) -> str:
    k = (kind or "").lower()
    if "model" in k:
        return "optional model-assisted role (disabled)"
    if "human" in k or "owner" in k:
        return "human decision"
    return "deterministic software"


def _label(state: str, *texts) -> str:
    return "STALE" if state == "UNKNOWN" and any(str(t or "").startswith("STALE") for t in texts) else state


def _node(nid, ntype, dept, title, represents, *, state, implementation, actor, observed=None, inputs=(), outputs=(),
          latest=None, result=None, data_mode=None, freshness=None, blocker=None, evidence=(), simulation=False, extra=None):
    return {"id": nid, "type": ntype, "dept": dept, "title": title, "represents": represents, "state": state,
            "label": _label(state, blocker, result), "implementation": implementation, "actor": actor,
            "observed_utc": observed, "inputs": list(inputs), "outputs": list(outputs), "latest_run": latest,
            "result": result, "data_mode": data_mode, "freshness": freshness or ("observed " + observed if observed
                                                                                else "never observed"),
            "blocker": blocker, "evidence": list(evidence), "simulation": simulation, **(extra or {})}


def _task_node(t: dict, dept: str) -> dict:
    impl = t.get("handler") or "NOT IMPLEMENTED"
    if t.get("state") == "NOT IMPLEMENTED":
        impl = "NOT IMPLEMENTED"
    return _node(t["id"], "task", dept, t["title"], t.get("purpose") or "", state=t["state"], implementation=impl,
                 actor=_actor(t.get("kind")), observed=t.get("latest_run_utc"), inputs=t.get("inputs") or [],
                 outputs=[t["output"]] if t.get("output") else [], latest=t.get("latest_run_utc"), result=t.get("outcome"),
                 data_mode=t.get("data_mode"), freshness=t.get("freshness"), blocker=t.get("blocker"),
                 evidence=[{"label": e} for e in (t.get("evidence") or [])],
                 simulation=bool(t.get("simulation_only")),
                 extra={"note": t.get("note"), "execution_path": t.get("execution_path")})


def _release_item(release: dict, iid: str) -> dict:
    return next((i for c in release.get("categories", []) for i in c["items"] if i["id"] == iid), {})


def _ev_links(paths) -> list[dict]:
    return [{"label": p, "href": f"/api/release/evidence?path={p}"} for p in paths]


def build(desk: dict, release: dict, sim: dict | None, now: datetime) -> dict:
    gen = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    nodes: dict[str, dict] = {}
    for dep in desk.get("departments", []):
        for t in dep.get("tasks", []):
            if dep["id"] == "command":
                continue
            nodes[t["id"]] = _task_node(t, HOME.get(t["id"], dep["id"]))

    # ---------------------------------------------------------------- tasks the desk does not list yet (from records)
    def rel_state(item):
        return {"VERIFIED": "SUCCEEDED", "TESTED_OFFLINE": "IDLE", "IMPLEMENTED_UNVERIFIED": "IDLE", "MISSING": "NOT IMPLEMENTED",
                "OWNER_DECISION": "BLOCKED"}.get(item.get("status"), "UNKNOWN")
    ex7, ex13, ex1 = _release_item(release, "EX7"), _release_item(release, "EX13"), _release_item(release, "EX1")
    nodes["ex_core"] = _node(
        "ex_core", "task", "execution", "Execution core", "Intent -> checks -> append-only ledger -> broker port -> fills",
        state=rel_state(ex1), implementation="trading/execution_lab/lab.py, ledger.py, session_limits.py",
        actor="deterministic software", observed=gen, latest=None, data_mode="OFFLINE TESTS ONLY",
        result=f"{ex1.get('label')}: {ex1.get('scope', '')}; session limits {ex7.get('label', 'UNKNOWN')}",
        evidence=_ev_links(ex1.get("evidence", [])), simulation=True,
        freshness="computed from the release checklist at request time")
    nodes["ex_paper"] = _node(
        "ex_paper", "task", "execution", "Paper transport and supervised runner",
        "Paper-only HTTPS writes behind the owner's written authorization", state=rel_state(ex13),
        implementation="built (paper-only transport and supervised runner); never run against Alpaca",
        actor="deterministic software, started by the owner", observed=gen, data_mode="NEVER CONNECTED",
        result=f"{ex13.get('label')}: {ex13.get('scope', '')}",
        blocker="Every broker write is refused: owner settings not recorded in code, no written authorization, "
                "Milestone 1 not accepted, and the open blocking issues in the decision sheet.",
        evidence=_ev_links(ex13.get("evidence", [])), freshness="computed from the release checklist at request time")
    if sim:
        nodes["ex_sim"] = _node(
            "ex_sim", "task", "execution", f"Execution simulation ({sim['id']})", sim["title"],
            state="SUCCEEDED" if sim.get("passed") else "FAILED", implementation="trading/execution_lab/scenarios.py",
            actor="deterministic software (SIMULATION)", observed=gen, latest=gen,
            result=f"{len(sim.get('events', []))} ledger events; expectations "
                   f"{'all met' if sim.get('passed') else 'NOT all met'}",
            data_mode="LOCAL EXECUTION SIMULATION · fake broker · synthetic instrument, prices and clock",
            freshness="computed in memory for this request (not a recorded run)", simulation=True)
    rv = _release_item(release, "AU2")
    nodes["rv_release"] = _node(
        "rv_release", "task", "review", "Release checklist and paper-test decisions",
        "Four categories judged separately; owner decisions", state="BLOCKED" if release else "UNKNOWN",
        implementation="trading/dashboard/release_checklist.py", actor="deterministic software + human decisions",
        observed=gen, result=release.get("release"), blocker=f"{rv.get('label', 'UNKNOWN')}: {rv.get('scope', '')}",
        evidence=_ev_links(["docs/RELEASE_CHECKLIST.md", "docs/PAPER_TEST_DECISION_SHEET.md"]),
        freshness="computed at request time")
    acc = nodes.get("op_acceptance", {})
    nodes["rc_dry_run_exposure"] = _node(
        "rc_dry_run_exposure", "task", "reconciliation", "Dry-run broker exposure evidence",
        "Read-only broker checks (positions, open orders) at pre-open, 09:25 and 15:55 ET",
        state=acc.get("state", "UNKNOWN"), implementation="trading/operations (frozen; read through its stored reports)",
        actor="deterministic software", observed=acc.get("observed_utc"), data_mode="REAL broker reads (GET)",
        result=acc.get("result"), blocker=acc.get("blocker"))

    # ---------------------------------------------------------------- artifacts (datasets, specs, reports, incidents)
    def art(nid, dept, title, represents, state, **kw):
        nodes[nid] = _node(nid, "artifact", dept, title, represents, state=state, actor=kw.pop("actor", "record"), **kw)
    col = nodes.get("dc_collection", {})
    art("ds_monitor", "data", "Monitoring store (live IEX, delayed-SIP comparison)",
        "The monitoring store (live IEX capture, delayed-SIP comparison): operational evidence; NOT a research dataset "
        "and NOT a strategy input",
        col.get("state", "UNKNOWN"), implementation="trading/monitor (worker, quality, reliability)",
        observed=col.get("observed_utc"), data_mode="REAL monitoring records", result=col.get("result"))
    prov = nodes.get("ea_provenance", {})
    art("ds_history", "data", "Development history (2016-2021 SPY bars)",
        "data/history manifest with provenance; validation and final periods never retrieved",
        prov.get("state", "UNKNOWN"), implementation="trading/history.py", result=prov.get("result"),
        observed=prov.get("observed_utc"), data_mode="REAL historical (development period only)")
    strat = release.get("strategy") or "UNKNOWN"
    art("spec_active", "research", "Approved active strategy", "config/approved_strategies.json",
        "NOT IMPLEMENTED" if strat == "NO APPROVED ACTIVE STRATEGY" else "IDLE",
        implementation="owner approval (none)", actor="human decision", result=strat, observed=gen,
        evidence=_ev_links(["config/approved_strategies.json"]))
    locks = nodes.get("ea_locks", {})
    for sid, title in (("spec_001", "Experiment 001 intraday momentum"), ("spec_002", "Experiment 002 opening-range breakout")):
        art(sid, "research", title + " (CLOSED: failed development rules)", "Locked specification and its runs",
            "CLOSED", implementation="research/<id>/SPEC.md, trading/experiment.py", result=locks.get("result"),
            observed=locks.get("observed_utc"), data_mode="REAL historical (development period)",
            evidence=_ev_links(["research/FAILURE_COMPARISON_001_002.md"]))
    tr = desk.get("trace")
    rep_date = tr.get("session_date") if tr else None
    art("rep_daily", "archive", f"Finalized daily report {rep_date or '(none traced)'}",
        "Monitoring evidence report, amend-only", "SUCCEEDED" if tr and tr.get("status") == "COMPLETED" else "UNKNOWN",
        implementation="trading/monitor/reliability.py", observed=tr.get("finished_utc") if tr else None,
        result=f"evidence trace {tr['run_id']}" if tr else None,
        evidence=([{"label": "stored report (JSON)", "href": f"/api/monitor/report?date={rep_date}"}] if rep_date else []))
    inc = nodes.get("op_incidents", {})
    art("inc_log", "operations", "Incidents", "Open and resolved incidents from failed checks",
        inc.get("state", "UNKNOWN"), implementation="trading/monitor/readiness.py",
        observed=inc.get("observed_utc"), result=inc.get("result"), blocker=inc.get("blocker"))
    if sim:
        kinds = [e["kind"] for e in sim.get("events", [])]
        art("sim_orders", "execution", f"Simulated order lifecycle ({sim['id']}, SYNTHETIC)",
            "Intent, gates, acknowledgement and fills in the fake-broker ledger", "SUCCEEDED" if sim.get("passed") else "FAILED",
            implementation="trading/execution_lab", observed=gen, simulation=True,
            data_mode="LOCAL EXECUTION SIMULATION", result=", ".join(f"{k} ×{kinds.count(k)}" for k in LIFECYCLE if k in kinds),
            extra={"duplicates_suppressed": len(sim.get("duplicates", []))})
        rec = [e for e in sim.get("events", []) if e["kind"].startswith("reconciliation")]
        art("sim_recon", "reconciliation", f"Simulated reconciliation result ({sim['id']}, SYNTHETIC)",
            "Ledger versus fake broker", ("SUCCEEDED" if rec and rec[-1]["kind"] == "reconciliation_complete" else
                                          "FAILED" if rec else "UNKNOWN"),
            implementation="trading/execution_lab/lab.py: reconcile", observed=gen, simulation=True,
            data_mode="LOCAL EXECUTION SIMULATION", result=rec[-1]["kind"] if rec else "no reconciliation in this scenario")
    nodes["hub"] = _node("hub", "hub", "command", "Command Centre", "What happened, why, and what is blocked",
                         state="SUCCEEDED", implementation="trading/dashboard/desk.py: command_centre; connected.py",
                         actor="deterministic software", observed=gen,
                         result=((desk.get("command_centre") or {}).get("next_eligible") or {}).get("action"),
                         freshness="computed at request time")

    # ---------------------------------------------------------------- edges
    edges: list[dict] = []
    trace_steps = {t["task"]: t for t in (tr or {}).get("tasks", [])}

    def edge(a, b, kind, basis, note, event_id=None, ts=None):
        if a in nodes and b in nodes:
            edges.append({"id": f"{a}>{b}:{kind}", "from": a, "to": b, "kind": kind, "basis": basis, "note": note,
                          "event_id": event_id, "event_utc": ts})

    def trace_edge(a, b, kind, step, note):
        st = trace_steps.get(step)
        rec = bool(st and st.get("status") in ("SUCCEEDED", "REUSED"))
        edge(a, b, kind, "runtime record" if rec else "declared in code", note,
             f"{tr['run_id']}:{step}:{st['status']}" if rec else None, st.get("finished_utc") if rec else None)
    trace_edge("ds_monitor", "dc_inventory", "consumes", "capture_inventory", "bars and worker runs")
    trace_edge("ds_monitor", "dc_structural", "consumes", "structural_validation", "bars")
    trace_edge("ds_monitor", "dc_iex_sip", "consumes", "iex_sip_comparison", "q_runs, q_compare, q_state")
    trace_edge("ds_monitor", "dc_revisions", "consumes", "revision_tracking", "observation revisions")
    for up in ("dc_inventory", "dc_structural", "dc_iex_sip", "dc_revisions"):
        trace_edge(up, "op_reliability", "required", "reliability_assessment", "input to the reliability assessment")
    trace_edge("op_reliability", "rep_daily", "produces", "report_finalization", "stored, amend-only report")
    trace_edge("rep_daily", "ea_reports", "evidence", "report_finalization", "report integrity re-checked")
    edge("ds_history", "rl_replay", "consumes", "declared in code", "development bars only (held-out never retrieved)")
    edge("rl_costs", "rl_replay", "required", "declared in code", "cost assumptions")
    edge("spec_001", "rl_evaluation", "evidence", "runtime record", "failed development rules")
    edge("spec_002", "rl_evaluation", "evidence", "runtime record", "failed development rules")
    edge("ea_locks", "spec_001", "evidence", "runtime record", "experiment lock")
    edge("rl_evaluation", "rl_review", "produces", "runtime record", "strategy failure review workflow")
    edge("spec_active", "ex_core", "required", "declared in code", "strategy intents need an approved strategy")
    for r in ("ro_sizing", "ro_exposure", "ro_loss_halt"):
        edge(r, "ex_core", "required", "declared in code", "risk checks inside the execution core (simulation-tested)")
    edge("ex_core", "ex_paper", "required", "declared in code", "the runner drives the execution core")
    edge("ro_order_gate", "ex_paper", "required", "declared in code", "order guard before every write")
    edge("op_acceptance", "ex_paper", "required", "declared in code", "Milestone 1 must be accepted first")
    edge("rv_release", "ex_paper", "required", "declared in code", "owner settings and written authorization")
    edge("ex_sim", "sim_orders", "produces", "runtime record", "in-memory ledger for this request (SYNTHETIC)")
    edge("sim_orders", "sim_recon", "consumes", "runtime record", "fake broker versus ledger (SYNTHETIC)")
    edge("ro_reconciliation", "sim_recon", "evidence", "runtime record", "offline verification only")
    edge("ex_paper", "ro_reconciliation", "proposed", "declared in code", "reconcile against Alpaca paper: NEVER RUN")
    edge("op_dry_run", "rc_dry_run_exposure", "produces", "declared in code", "read-only broker exposure checks")
    edge("op_health", "op_dry_run", "required", "declared in code", "start-up and health before the session")
    edge("op_incidents", "inc_log", "produces", "declared in code", "incident records")
    edge("op_health", "op_incidents", "produces", "declared in code", "failed checks open incidents")
    edge("ro_dry_run_gate", "op_dry_run", "required", "declared in code", "the dry run's entry gate (always denies)")
    for d in ("op_health", "rep_daily", "rv_release", "inc_log", "ex_paper", "spec_active"):
        edge(d, "hub", "evidence", "declared in code", "read by the Command Centre")

    # ---------------------------------------------------------------- upstream blocking (never overwrites own state)
    for n in nodes.values():
        n["blocked_by"] = [e["from"] for e in edges if e["to"] == n["id"] and e["kind"] in ("required", "consumes")
                           and nodes[e["from"]]["state"] not in GOOD]
        n["downstream"] = [e["to"] for e in edges if e["from"] == n["id"]]

    # ---------------------------------------------------------------- recorded transitions (for one-time animation)
    events = [{"id": e["event_id"], "edge": e["id"], "ts_utc": e["event_utc"], "what": e["note"]}
              for e in edges if e["event_id"]]
    seen, uniq = set(), []
    for ev in sorted(events, key=lambda x: (x["ts_utc"] or "", x["id"])):
        if ev["id"] not in seen:
            seen.add(ev["id"])
            uniq.append(ev)

    # ---------------------------------------------------------------- departments (the city) from the same nodes
    depts = []
    for did, name, scope in DEPARTMENTS:
        ns = [n for n in nodes.values() if n["dept"] == did]
        counts = {}
        for n in ns:
            counts[n["label"]] = counts.get(n["label"], 0) + 1
        if any(n["blocked_by"] for n in ns):          # an upstream problem blocks this department's work
            counts["BLOCKED BY UPSTREAM"] = sum(1 for n in ns if n["blocked_by"])
        worst = next((s for s in ("FAILED", "BLOCKED", "BLOCKED BY UPSTREAM", "STALE", "UNKNOWN", "NOT IMPLEMENTED")
                      if counts.get(s)), None)
        worst = "BLOCKED" if worst == "BLOCKED BY UPSTREAM" else worst
        depts.append({"id": did, "name": name, "scope": scope, "node_ids": [n["id"] for n in ns], "counts": counts,
                      "headline": worst or ("RUNNING" if counts.get("RUNNING") else "SUCCEEDED" if counts.get("SUCCEEDED")
                                            else "IDLE")})

    trace_out = None
    if tr:
        trace_out = {"run_id": tr["run_id"], "session_date": tr["session_date"], "status": tr["status"],
                     "steps": [{"step": t["task"], "node": TRACE_STEP_TASK.get(t["task"]), "status": t["status"],
                                "reused_from": t.get("reused_from"), "attempt": t.get("attempt"),
                                "finished_utc": t.get("finished_utc"), "error": t.get("error"),
                                "output_fingerprint": t.get("output_fingerprint"),
                                "inputs": {k: v.get("fingerprint") for k, v in
                                           ((t.get("inputs") or {}).get("input_refs") or {}).items()}}
                               for t in tr.get("tasks", [])],
                     "report_link": f"/api/monitor/report?date={tr['session_date']}",
                     "note": "Operational evidence trace. Monitoring data is not a strategy input."}
    sim_out = None
    if sim:
        sim_out = {"id": sim["id"], "title": sim["title"], "label": "SIMULATION: fake broker, synthetic instrument, "
                   "prices and clock. Not a broker result.",
                   "events": [{"seq": e["seq"], "kind": e["kind"], "order_id": e["order_id"], "source": e["source"],
                               "event_id": e["event_id"],
                               "qty_exact": (str(e["payload"].get("qty")) if e["payload"].get("qty") is not None else None),
                               "detail": {k: e["payload"][k] for k in ("price", "exec_id", "broker_order_id", "reasons", "cum_qty")
                                          if k in e["payload"]}}
                              for e in sim.get("events", []) if e["kind"] in LIFECYCLE],
                   "duplicates_suppressed": len(sim.get("duplicates", []))}
    return {"label": "real records + one clearly labelled SIMULATION · read-only · no orders exist",
            "generated_utc": gen, "strategy": strat, "departments": depts, "nodes": list(nodes.values()), "edges": edges,
            "events": uniq[-50:], "trace": trace_out, "simulation": sim_out, "edge_kinds": EDGE_KINDS, "bases": BASES,
            "release": {"release": release.get("release"), "decisions": "docs/PAPER_TEST_DECISION_SHEET.md"},
            "limits": {"max_nodes": 80, "max_events": 50}}


def collect(scenario: str | None = None, now: datetime | None = None) -> dict:
    from trading.dashboard import desk as D, release_checklist as R
    from trading.execution_lab import scenarios as X
    from trading.execution_lab.quantity import jsonable
    now = now or datetime.now(timezone.utc)
    ids = {s[0] for s in X.SCENARIOS}
    sid = scenario if scenario in ids else DEFAULT_SCENARIO
    return jsonable(build(D.collect(now=now), R.collect(), X.run(sid), now))
