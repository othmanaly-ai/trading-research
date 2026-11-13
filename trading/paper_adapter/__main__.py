"""Supervised paper-order mechanics session: owner-run command line (normal PowerShell window only).

    python -m trading.paper_adapter check      # OFFLINE: what still blocks the session (no network, no credentials)
    python -m trading.paper_adapter observe    # read-only: poll and reconcile an existing session's records
    python -m trading.paper_adapter run        # the scripted session; refused unless EVERY gate passes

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
from datetime import datetime, timedelta, timezone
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
    d = Path(base) / "TradingProject" / "paper_mechanics"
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


def _quote_fn(symbol: str | None):
    """Latest IEX quote through the existing read-only client (GET, data host). Real-time IEX on the free plan."""
    if not symbol:
        return None
    from trading.alpaca_client import ReadOnlyAlpacaClient, load_credentials
    client = ReadOnlyAlpacaClient(*load_credentials())

    def latest():
        end = datetime.now(timezone.utc)
        res = client.get_quotes(symbol, (end - timedelta(seconds=60)).isoformat(), end.isoformat(), "iex", 1)
        q = (res.get("quotes") or [])[-1:] or [None]
        return {"bid": float(q[0]["bp"]), "ask": float(q[0]["ap"])} if q[0] else None
    return latest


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
                                 quote_fn=_quote_fn(S.APPROVED_SETTINGS.symbol), restart=restart)
    holder["s"] = s
    return s


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m trading.paper_adapter", description=__doc__.split("\n\n")[0])
    ap.add_argument("cmd", choices=["check", "observe", "run"])
    a = ap.parse_args(argv)
    if a.cmd == "check":
        out = check()
    elif a.cmd == "observe":
        s = _session(restart=True)
        s.observe()
        out = s.report()
    else:
        out = _session(restart=False).run()
    print(json.dumps(out, indent=1, default=str))
    return 0 if a.cmd != "run" or str(out.get("status", "")).startswith("COMPLETE") else 1


if __name__ == "__main__":
    sys.exit(main())
