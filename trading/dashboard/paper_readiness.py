"""Paper test readiness and order path (city "Execution lab"). Read-only; it runs nothing and enables nothing.

Composes existing records only:
- acceptance: the operations snapshot the city already reads (UNKNOWN when this process cannot see the records);
- intended account and authorization file: `execution_readiness` (a file that exists is never "authorized");
- settings: the recorded item-17 values (policy, session limits, runner settings), each with its source;
- stages: the release checklist's implemented / tested offline / tested against paper / authorized;
- order paths: ledger events folded by `execution_lab.order_path`, kept in two separate sources:
  SIMULATION (one synthetic offline scenario, computed in memory) and PAPER (supervised-session ledgers, opened
  read-only; none exists until the owner runs an authorized session).
It opens no broker connection and imports no order code.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

LABEL = "PAPER TEST READINESS · records only · approves nothing · sends nothing"
SIM_LABEL = "SIMULATION · synthetic instrument, prices and clock · fake in-memory broker · never a paper or live order"
PAPER_LABEL = "PAPER · Alpaca paper account (supervised session ledgers) · never live"
ACCEPT_CMD = "python -m trading.operations acceptance (normal PowerShell)"


def _acceptance() -> dict:
    try:
        from trading.operations import snapshot
        snap = snapshot.collect()
    except Exception as exc:                                   # unreadable is UNKNOWN, never a count
        return {"status": "UNKNOWN", "evidence": f"operations records unreadable: {type(exc).__name__}",
                "authoritative": ACCEPT_CMD}
    acc = snap.get("acceptance") or {}
    if snap.get("records_visible") is False or not snap.get("available") or "current_streak" not in acc:
        return {"status": "UNKNOWN", "evidence": snap.get("note") or "operations records not visible to this process",
                "authoritative": ACCEPT_CMD}
    recent = [s for s in acc.get("sessions", []) if s.get("classification") != "PENDING"][-5:]
    return {"status": "MET" if acc.get("accepted") else "NOT MET", "streak": acc.get("current_streak"),
            "required": acc.get("required_consecutive_passes"), "accepted_on": acc.get("accepted_on"),
            "recent": [{"session_date": s["session_date"], "classification": s["classification"],
                        "fingerprints": s.get("fingerprints", []), "reasons": s.get("reasons", [])[:2]} for s in recent],
            "evidence": f"streak {acc.get('current_streak')} of {acc.get('required_consecutive_passes')}, read by this "
                        "server from the operations records", "authoritative": ACCEPT_CMD}


def _settings() -> dict:
    from trading.execution_lab.paper_test_settings import APPROVED_SETTINGS
    from trading.execution_lab.policy import APPROVED
    from trading.execution_lab.session_limits import APPROVED_LIMITS
    groups = [("Execution policy (A1-A6)", "trading/execution_lab/policy.py", APPROVED.table(), APPROVED.label),
              ("Session limits (S1)", "trading/execution_lab/session_limits.py", APPROVED_LIMITS.table(), APPROVED_LIMITS.label),
              ("Runner settings", "trading/execution_lab/paper_test_settings.py", APPROVED_SETTINGS.table(),
               APPROVED_SETTINGS.label)]
    out = [{"group": g, "code": c, "label": lab, "rows": rows,
            "unset": [r["field"] for r in rows if r["status"] == "UNSET"]} for g, c, rows, lab in groups]
    return {"groups": out, "all_set": not any(g["unset"] for g in out),
            "source": "docs/PAPER_TEST_DECISION_SHEET.md (owner choices 2026-11-12; quote age recorded 2026-11-13); "
                      "recorded in code 2026-11-17 (item 17)",
            "not_settings": "test date, window, expiry and plan hash exist only in the owner's written authorization"}


def _paper_sessions(records: Path | None = None) -> dict:
    from trading.execution_lab.paper_test_settings import records_dir
    from trading.execution_lab import order_path
    from trading.dashboard import fill_journal
    d = records if records is not None else records_dir()
    if d is None:
        return {"status": "UNKNOWN", "note": "LOCALAPPDATA is not set: the session records cannot be located", "sessions": []}
    if records is None:
        try:
            from trading.operations.paths import virtualization_problem
            problem = virtualization_problem()
        except Exception as exc:
            problem = f"records location unreadable: {type(exc).__name__}"
        if problem:
            return {"status": "UNKNOWN", "note": problem, "dir": str(d), "sessions": []}
    files = sorted(d.glob("*.sqlite")) if d.is_dir() else []
    if not files:
        return {"status": "NONE", "dir": str(d), "sessions": [],
                "note": "No paper session has run: no supervised-session ledger exists. Nothing has been sent to "
                        "Alpaca's paper API."}
    sessions = []
    for f in files:
        try:
            db = sqlite3.connect(f"{f.resolve().as_uri()}?mode=ro", uri=True, timeout=2)
            db.row_factory = sqlite3.Row
            try:
                import json
                events = [dict(r) | {"payload": json.loads(r["payload_json"])}
                          for r in db.execute("SELECT * FROM events ORDER BY seq")]
                dups = [dict(r) for r in db.execute("SELECT * FROM duplicates ORDER BY seq")]
            finally:
                db.close()
            path = order_path.build(events, 0.0)          # quantities and states only; cash is not shown here
            sessions.append({"session": f.stem, "file": str(f), **path,
                             "fill_journal": fill_journal.journal(events, dups)})
        except Exception as exc:                               # an unreadable ledger is shown, never skipped silently
            sessions.append({"session": f.stem, "file": str(f), "error": f"unreadable: {type(exc).__name__}: {exc}"})
    return {"status": "RECORDED", "dir": str(d), "sessions": sessions,
            "note": "Read-only view of the supervised session ledgers (opened read-only); quantities and states only."}


def _simulation(scenario: str | None) -> dict:
    from trading.execution_lab import order_path
    from trading.execution_lab import scenarios as X
    from trading.execution_lab.lab import LabConfig
    ids = [s for s, _, _ in X.SCENARIOS]
    sid = scenario if scenario in ids else "s14"            # s14: stop after a confirmed fill (the paper test's method)
    r = X.run(sid)
    return {"scenario": sid, "title": r["title"], "scenarios": [{"id": s, "title": t} for s, t, _ in X.SCENARIOS],
            "passed": r["passed"], **order_path.build(r["events"], LabConfig().start_cash)}


def _next_blocker(acc: dict, account: dict, settings: dict, auth: dict, paper: dict) -> list[dict]:
    """Every outstanding prerequisite in the order it must be met. Each names its evidence; none is assumed met."""
    out = []
    if acc["status"] == "UNKNOWN":
        out.append({"id": "M1", "blocker": "Milestone 1 acceptance count UNKNOWN to this view", "evidence": acc["evidence"],
                    "action": f"run {acc['authoritative']}"})
    elif acc["status"] != "MET":
        out.append({"id": "M1", "blocker": f"Milestone 1 not accepted: {acc['streak']} of {acc['required']} consecutive "
                    "PASS sessions on one fingerprint", "evidence": "; ".join(f"{s['session_date']} {s['classification']}"
                                                                           for s in acc.get("recent", [])),
                    "action": "start the dry run before 09:25 ET on each session day (docs/OPERATIONS.md); "
                              f"authoritative count: {acc['authoritative']}"})
    if account.get("status") != "MET":
        out.append({"id": "S2", "blocker": "Intended paper account not confirmed", "evidence": account.get("evidence", ""),
                    "action": "owner confirmation (config/intended_paper_account.json)"})
    if not settings["all_set"]:
        out.append({"id": "17", "blocker": "Owner settings not all recorded in code",
                    "evidence": "; ".join(f"{g['group']}: {', '.join(g['unset'])}" for g in settings["groups"] if g["unset"]),
                    "action": "owner decision (approval-sheet item 17)"})
    if auth.get("status") == "NOT GIVEN":
        out.append({"id": "S5/S6", "blocker": "No test date and no written authorization", "evidence": auth.get("evidence", ""),
                    "action": "after acceptance the owner chooses a date and writes config/paper_order_test_authorization.json "
                              "(template: docs/PAPER_MECHANICS_SESSION_PLAN.md section 11); never written by software"})
    else:
        out.append({"id": "S6", "blocker": "Written authorization present but NOT validated by this view",
                    "evidence": auth.get("evidence", ""),
                    "action": "run the paper session's offline `check` command in normal PowerShell (sends nothing)"})
    if paper["status"] != "RECORDED":
        out.append({"id": "EX14", "blocker": "No supervised paper session has run", "evidence": paper.get("note", ""),
                    "action": "the supervised session itself, with the owner present, after every item above"})
    return out


def collect(scenario: str | None = None, *, paper_records: Path | None = None) -> dict:
    from trading.dashboard import execution_readiness as R
    from trading.dashboard import release_checklist
    from trading.dashboard import fill_journal
    from trading.execution_lab.scenarios import jsonable
    rd = {i["id"]: i for i in R.collect()["items"]}
    acc = _acceptance()
    settings = _settings()
    paper = _paper_sessions(paper_records)
    rel = release_checklist.collect()
    stages = [{"id": it["id"], "requirement": it["requirement"], "status": it["status"], "label": it["label"],
               "stages": it.get("stages"), "decision": it.get("decision")}
              for c in rel["categories"] if c["id"] in ("execution", "authorization") for it in c["items"]]
    blockers = _next_blocker(acc, rd.get("account", {}), settings, rd.get("authorization", {}), paper)
    return jsonable({
        "label": LABEL, "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "acceptance": acc, "account": rd.get("account"), "authorization": rd.get("authorization"),
        "order_submission": "DISABLED unless the owner sets TRADING_MODE=paper and ORDER_SUBMISSION_ENABLED=true in the "
                            "supervised session's own window; this server never loads them",
        "settings": settings, "stages": stages,
        "next_blocker": blockers[0] if blockers else None, "blockers": blockers,
        "simulation": {"label": SIM_LABEL, **_simulation(scenario)},
        "paper": {"label": PAPER_LABEL, **paper},
        "fill_journal_synthetic": fill_journal.synthetic(),
        "note": "Passing order mechanics shows order handling only. It does not establish that any strategy is profitable.",
    })
