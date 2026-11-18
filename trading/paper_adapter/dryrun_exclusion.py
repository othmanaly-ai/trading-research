"""Dry-run exclusion: no paper write while a Milestone 1 dry-run runner or session exists for the session date.

The documented policy (docs/PAPER_TEST_DECISION_SHEET.md, blocking issue "dry-run exclusion check";
docs/PAPER_MECHANICS_SESSION_PLAN.md section 3, C1): a supervised paper session must not run while the dry run is
running, or on a day a dry-run session is scheduled or recorded. Both use the same paper account: the dry run's
broker-verified exposure checks would see the test's orders and record the day as failed, and its records would mix
with test activity. Unreadable or ambiguous state counts as running (fail closed).

This module is pure: it judges EVIDENCE that the caller supplies. It never imports or changes the dry run's operations
code (the frozen Milestone 1 implementation). The owner-run launcher (`python -m trading.paper_adapter`) supplies:
- `snapshot`: the operations status snapshot (`trading.operations.snapshot.collect`, read-only), and
- `runner_processes`: the process ids whose command line runs the dry-run runner (`trading.operations run`), or None
  when the process table could not be read.

What counts as "scheduled": the project has no scheduler (no Windows scheduled task; CLAUDE.md forbids installing one
without an owner decision). A dry-run session therefore exists only once someone starts the runner, which appears as a
runner process or a run record. Both are checked before EVERY write, so a dry run started during the paper session
stops further writes. The owner's written authorization for the paper session's date is the owner's statement that no
dry run is planned that day (plan section 3, C1).
"""

from __future__ import annotations


def reasons(evidence_fn, session_date: str) -> list[str]:
    """Reasons a paper write is NOT allowed under the dry-run exclusion (empty = no conflicting dry run found)."""
    if evidence_fn is None:
        return ["DRY-RUN EXCLUSION NOT CONFIGURED: no dry-run evidence reader; write refused (fail closed)"]
    try:
        ev = evidence_fn()
    except Exception as exc:
        return [f"DRY-RUN STATE UNREADABLE ({type(exc).__name__}): write refused (fail closed)"]
    if not isinstance(ev, dict):
        return ["DRY-RUN STATE UNREADABLE: no evidence returned; write refused (fail closed)"]
    out = []
    procs = ev.get("runner_processes")
    if procs is None:
        out.append("DRY-RUN PROCESS TABLE UNREADABLE: cannot show that no dry-run runner is alive (fail closed)")
    elif procs:
        out.append(f"DRY-RUN RUNNER PROCESS ALIVE (pid {', '.join(str(p) for p in procs)}): no paper write while it runs")
    snap = ev.get("snapshot")
    if not isinstance(snap, dict):
        return out + ["DRY-RUN RECORDS UNREADABLE: no operations snapshot (fail closed)"]
    if snap.get("records_visible") is False:
        return out + [f"DRY-RUN RECORDS NOT VISIBLE from this process ({snap.get('note')}): fail closed"]
    if snap.get("available") is not True:
        return out + [f"DRY-RUN RECORDS UNAVAILABLE ({snap.get('note') or 'no reason given'}): fail closed"]
    today = (snap.get("today") or {}).get("date")
    if today != session_date:
        out.append(f"DRY-RUN EVIDENCE AMBIGUOUS: the snapshot describes {today!r}, not the paper session date "
                   f"{session_date} (fail closed)")
    run = snap.get("runner")
    if run is not None and not isinstance(run, dict):
        out.append("DRY-RUN RUN RECORD UNREADABLE (fail closed)")
    elif run:
        if run.get("alive") is True:
            out.append(f"DRY-RUN RUNNER ALIVE by its records (run {run.get('run_id')}, heartbeat "
                       f"{run.get('heartbeat_age_s')} s ago)")
        elif run.get("alive") is not False:
            out.append(f"DRY-RUN RUNNER STATE AMBIGUOUS (run {run.get('run_id')}: alive={run.get('alive')!r}); fail closed")
        if run.get("session_date") == session_date:
            out.append(f"DRY-RUN SESSION RECORDED FOR {session_date} (run {run.get('run_id')}, started "
                       f"{run.get('started_utc')}): no paper session on a dry-run day")
    decisions = snap.get("today_decisions")
    if not isinstance(decisions, dict) or not isinstance(decisions.get("recorded"), int):
        out.append("DRY-RUN DECISION COUNT UNREADABLE (fail closed)")
    elif today == session_date and decisions["recorded"] > 0:
        out.append(f"DRY-RUN DECISIONS RECORDED FOR {session_date} ({decisions['recorded']}): a dry-run session exists")
    reports = snap.get("recent_reports")
    if not isinstance(reports, list):
        out.append("DRY-RUN REPORTS UNREADABLE (fail closed)")
    elif any(isinstance(r, dict) and r.get("session_date") == session_date for r in reports):
        out.append(f"DRY-RUN REPORT EXISTS FOR {session_date}: a dry-run session was recorded that day")
    return out


def summary(evidence_fn, session_date: str) -> tuple[list[str], str]:
    """(reasons, evidence text) for the preflight display."""
    r = reasons(evidence_fn, session_date)
    return r, ("no dry-run runner process, run record, decision or report for " + session_date) if not r else "; ".join(r)
