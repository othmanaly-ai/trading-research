"""The owner's written authorization for ONE supervised paper-order mechanics session. Read-only here.

`config/paper_order_test_authorization.json` is written by the OWNER only (template: docs/PAPER_MECHANICS_SESSION_PLAN.md
section 11). This module never creates or edits it. It does not exist today, so every write is refused.

`check()` runs before EVERY broker write (through the session's write gate). Any reason blocks the write:
- the file is missing, unreadable, incomplete, or still holds template placeholders;
- `plan_sha256` differs from the plan file's current SHA-256 (the plan changed after approval);
- `account_ref` is not the owner-confirmed intended account, or `host` is not the paper host;
- today (America/New_York) is not `session_date`, the time is outside `window_et`, or `expires_utc` has passed;
- `authorized_utc` is in the future.
Expiry ends the permission to SEND. It cancels nothing at the broker; open orders and positions stay outstanding.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "config" / "paper_order_test_authorization.json"
PLAN = ROOT / "docs" / "PAPER_MECHANICS_SESSION_PLAN.md"
PAPER_HOST = "https://paper-api.alpaca.markets"
ET = ZoneInfo("America/New_York")
TEXT_FIELDS = ("scope", "plan", "plan_sha256", "account_ref", "host", "session_date", "window_et", "symbol",
               "authorized_by", "authorized_utc", "expires_utc")
NUMBER_FIELDS = ("max_qty_per_order", "max_position", "max_open_orders", "max_entry_orders", "max_cleanup_orders",
                 "max_cancels", "max_notional", "test_loss_limit", "max_unprotected_seconds")
_WINDOW = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")


def plan_sha256(path: Path = PLAN) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _utc(s: str) -> datetime:
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("timestamp without a time zone")
    return d.astimezone(timezone.utc)


def load(path: Path = PATH) -> tuple[dict | None, list[str]]:
    """(authorization, reasons). Never creates the file. Structure only; time and identity are in check()."""
    if not path.exists():
        return None, ["NO WRITTEN AUTHORIZATION: config/paper_order_test_authorization.json does not exist (owner only)"]
    try:
        a = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, [f"AUTHORIZATION UNREADABLE ({type(exc).__name__}): blocked"]
    if not isinstance(a, dict):
        return None, ["AUTHORIZATION INVALID: not a JSON object"]
    r = []
    if a.get("schema") != 1:
        r.append("AUTHORIZATION INVALID: schema must be 1")
    for f in TEXT_FIELDS:
        v = a.get(f)
        if not isinstance(v, str) or not v.strip() or "<" in v or ">" in v:
            r.append(f"AUTHORIZATION INCOMPLETE: {f} missing or still a placeholder")
    for f in NUMBER_FIELDS:
        v = a.get(f)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
            r.append(f"AUTHORIZATION INCOMPLETE: {f} must be a positive number")
    if not isinstance(a.get("order_types"), list) or not a["order_types"] or any(
            not isinstance(x, str) or "<" in x for x in a["order_types"]):
        r.append("AUTHORIZATION INCOMPLETE: order_types must list the allowed order types")
    return (a if not r else None), r


def window_bounds(auth: dict) -> tuple[datetime, datetime]:
    m = _WINDOW.match(auth["window_et"])
    if not m:
        raise ValueError("window_et must be HH:MM-HH:MM")
    day = datetime.strptime(auth["session_date"], "%Y-%m-%d").date()
    start = datetime.combine(day, time(int(m[1]), int(m[2])), ET)
    end = datetime.combine(day, time(int(m[3]), int(m[4])), ET)
    if not start < end:
        raise ValueError("window_et start must be before its end")
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def check(auth: dict, now_utc: datetime, intended_ref: str | None, plan_path: Path = PLAN) -> list[str]:
    """Reasons the authorization does NOT permit a broker write now (empty = it does)."""
    r = []
    try:
        if auth["plan_sha256"] != plan_sha256(plan_path):
            r.append("PLAN CHANGED: plan_sha256 does not match the current plan file; re-approval needed")
    except OSError as exc:
        r.append(f"PLAN UNREADABLE ({type(exc).__name__}): blocked")
    if not intended_ref:
        r.append("INTENDED ACCOUNT NOT CONFIRMED (config/intended_paper_account.json)")
    elif auth["account_ref"] != intended_ref:
        r.append("AUTHORIZATION IS FOR A DIFFERENT ACCOUNT than the owner-confirmed one")
    if auth["host"] != PAPER_HOST:
        r.append(f"AUTHORIZATION HOST {auth['host']!r} is not the paper host")
    try:
        start, end = window_bounds(auth)
        expires, issued = _utc(auth["expires_utc"]), _utc(auth["authorized_utc"])
    except (ValueError, KeyError) as exc:
        return r + [f"AUTHORIZATION TIMES INVALID: {exc}"]
    if now_utc.astimezone(ET).date().isoformat() != auth["session_date"]:
        r.append(f"NOT THE AUTHORIZED DAY: authorized for {auth['session_date']} (ET)")
    if issued > now_utc:
        r.append("AUTHORIZATION TIME IS IN THE FUTURE")
    if not start <= now_utc < end:
        r.append(f"OUTSIDE THE AUTHORIZED WINDOW {auth['window_et']} ET")
    if now_utc >= expires:
        r.append("AUTHORIZATION EXPIRED: no further writes (open orders and positions are NOT cancelled by expiry)")
    return r
