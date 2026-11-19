"""Supervised paper-order mechanics session: owner-run command line (normal PowerShell window only).

    python -m trading.paper_adapter check      # OFFLINE: what still blocks the session (no network, no credentials)
    python -m trading.paper_adapter observe    # read-only: poll and reconcile an existing session's records, and
                                               # keep doing so until flat is verified or you press Ctrl+C
    python -m trading.paper_adapter run        # the scripted session; refused unless EVERY gate passes
    python -m trading.paper_adapter rehearse   # read-only rehearsal: one bounded pass of GET requests; no ledger,
                                               # no order; NOT an order-mechanics test (trading/paper_adapter/rehearsal.py)

INTERFACE HAZARD (documented 2026-11-18; behaviour deliberately unchanged): `observe` is session RECOVERY, not a
rehearsal. It opens today's session ledger and creates it if absent (a session_start record via GET /v2/account), and
it builds the write-capable transport (writes still pass the session's write gate). Run before a real session, it
leaves a ledger for that date, so `run` would then refuse that date and the readiness view would show a PAPER record.
Use `rehearse` for read-only checks; use `observe` only to recover a session that has already started.

Nothing here creates the authorization, records owner settings, or relaxes a check. `run` and `observe` refuse inside a
packaged app (for example a Claude desktop terminal), where Windows would show an app-private copy of the kill switch.
This launcher is the only paper_adapter file allowed to read the dry run's kill switch and Milestone 1 acceptance
(read-only; tests/test_operations_boundary.py lists exactly which names).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from trading.execution_lab import intended_account
from trading.execution_lab import ledger as L
from trading.paper_adapter import authorization as AUTH
from trading.paper_adapter import session as S


def _records_dir() -> Path:
    from trading.operations.paths import check_outside_onedrive          # same OneDrive / project-folder refusal
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        raise SystemExit("LOCALAPPDATA is not set; refusing to place session records")
    from trading.execution_lab.paper_test_settings import RECORDS_SUBDIR
    d = Path(base) / "TradingProject" / RECORDS_SUBDIR
    check_outside_onedrive(d)
    return d


def _refuse_inside_packaged_app() -> None:
    from trading.operations.paths import virtualization_problem
    problem = virtualization_problem()
    if problem:
        raise SystemExit(f"REFUSED: {problem}")


def _readers():
    from trading.operations.killswitch import state as kill_state
    from trading.operations.snapshot import collect as ops_snapshot

    def acceptance():
        snap = ops_snapshot()
        acc = snap.get("acceptance") or {}
        if snap.get("records_visible") is False or not acc:
            return False, "dry-run records not readable from this process"
        return bool(acc.get("accepted")), f"streak {acc.get('current_streak')} of {acc.get('required_consecutive_passes')}"
    return kill_state, acceptance


def _no_rate_limit_retry(_seconds) -> None:
    """Passed as the read-only client's `sleep`: the client sleeps only before repeating a GET after HTTP 429, so
    refusing here means exactly one attempt (the rehearsal's 'no retries' rule). The client file is not changed."""
    raise RuntimeError("HTTP 429 (rate limited) from the data host: not retried (rehearsal makes one attempt)")


def _quote_fn(symbol: str | None, *, retry_on_rate_limit: bool = True, http=None):
    """The NEWEST IEX quote record through the existing read-only client (GET /v2/stocks/{symbol}/quotes/latest on the
    data host; real-time IEX on the free plan). Returned raw; the session validates it (quotes.py).
    The supervised session keeps the client's default 429 handling; the rehearsal passes retry_on_rate_limit=False."""
    if not symbol:
        return None
    from trading.alpaca_client import ReadOnlyAlpacaClient, load_credentials
    from trading.paper_adapter.quotes import fetch_latest, latest_from_response
    kw = {} if retry_on_rate_limit else {"sleep": _no_rate_limit_retry}
    client = ReadOnlyAlpacaClient(*load_credentials(), http=http, **kw)

    def latest():
        return latest_from_response(symbol, fetch_latest(client, symbol, "iex"))
    return latest


def _runner_processes() -> list[int] | None:
    """Process ids whose command line runs the dry-run runner (`-m trading.operations run`). None = unreadable.
    Read-only (Get-CimInstance); the same query style as the monitor's readiness check, kept here because this
    package may not import monitoring code."""
    import subprocess
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
           "Where-Object { $_.CommandLine -like '*trading.operations*' -and $_.CommandLine -match '\\srun(\\s|$)' } | "
           "ForEach-Object { $_.ProcessId }")
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    try:
        return [int(x) for x in p.stdout.split()]
    except ValueError:
        return None


def _dryrun_evidence():
    from trading.operations.snapshot import collect as ops_snapshot
    return {"snapshot": ops_snapshot(), "runner_processes": _runner_processes()}


def check() -> dict:
    """Offline: settings, authorization structure and plan hash. No network, no credentials."""
    ref, ev = intended_account.load()
    auth, reasons = AUTH.load()
    if auth:
        reasons += [r for r in AUTH.check(auth, datetime.now(timezone.utc), ref, AUTH.PLAN)]
    reasons += S.settings_reasons(S.APPROVED, S.APPROVED_SESSION_LIMITS, S.APPROVED_SETTINGS, auth)
    if not ref:
        reasons.append(f"INTENDED ACCOUNT NOT CONFIRMED: {ev}")
    return {"ready_to_attempt": not reasons, "blockers": reasons,
            "note": "offline check only; on the day, `run` also checks the order guard, the account, the kill switch and "
                    "Milestone 1 acceptance before anything is sent"}


REHEARSAL_SUBDIR = "paper_rehearsal"      # never the session records folder: a rehearsal is not a session


def _refuse_write() -> None:
    raise PermissionError("rehearsal: read-only (no write is ever allowed)")


def rehearse() -> dict:
    """Read-only rehearsal against the paper account. GET only (twice enforced), bounded, no ledger, no loop."""
    import sqlite3
    _refuse_inside_packaged_app()
    from trading.paper_adapter import rehearsal as R
    from trading.paper_adapter.transport import PaperHttpTransport
    records = _records_dir()
    ledgers = []
    for f in sorted(records.glob("*.sqlite")) if records.is_dir() else []:    # opened read-only; never created here
        db = sqlite3.connect(f"{f.resolve().as_uri()}?mode=ro", uri=True, timeout=2)
        db.row_factory = sqlite3.Row
        try:
            ledgers.append([dict(r) | {"payload": json.loads(r["payload_json"])}
                            for r in db.execute("SELECT * FROM events ORDER BY seq")])
        finally:
            db.close()
    out = R.rehearse(PaperHttpTransport(write_gate=_refuse_write), now_fn=lambda: datetime.now(timezone.utc),
                     intended=intended_account.load(),
                     quote_fn=_quote_fn(S.APPROVED_SETTINGS.symbol, retry_on_rate_limit=False),
                     symbol=S.APPROVED_SETTINGS.symbol, max_quote_age_s=S.APPROVED_SETTINGS.max_quote_age_seconds,
                     ledgers=ledgers)
    d = records.parent / REHEARSAL_SUBDIR
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"rehearsal_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    out["saved_to"] = str(path)
    return out


def _session(restart: bool) -> S.SupervisedPaperSession:
    _refuse_inside_packaged_app()
    from trading.paper_adapter.transport import PaperHttpTransport
    d = _records_dir()
    d.mkdir(parents=True, exist_ok=True)
    day = datetime.now(timezone.utc).astimezone(S.ET).date().isoformat()
    path = d / f"{day}.sqlite"
    if not restart and path.exists():
        raise SystemExit(f"a session ledger for {day} already exists ({path}); use `observe` (the script never re-runs)")
    holder = {}
    transport = PaperHttpTransport(write_gate=lambda: holder["s"].write_gate())
    kill, acceptance = _readers()
    s = S.SupervisedPaperSession(transport, L.Ledger(str(path)), now_fn=lambda: datetime.now(timezone.utc),
                                 intended=intended_account.load(), kill_reader=kill, acceptance_reader=acceptance,
                                 quote_fn=_quote_fn(S.APPROVED_SETTINGS.symbol), restart=restart,
                                 dryrun_evidence=_dryrun_evidence)
    holder["s"] = s
    return s


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m trading.paper_adapter", description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["check", "observe", "run", "rehearse"])
    a = ap.parse_args(argv)
    if a.cmd == "check":
        out = check()
    elif a.cmd == "rehearse":                 # read-only; GET only; one bounded pass; no ledger
        out = rehearse()
    elif a.cmd == "observe":                  # read-only; keeps observing until flat is verified or Ctrl+C
        out = _session(restart=True).run()
    else:
        out = _session(restart=False).run()
    print(json.dumps(out, indent=1, default=str))
    if a.cmd == "rehearse":
        return 0 if str(out.get("overall", "")).startswith("PASS") else 1
    return 0 if a.cmd != "run" or str(out.get("status", "")).startswith("COMPLETE") else 1


if __name__ == "__main__":
    sys.exit(main())
