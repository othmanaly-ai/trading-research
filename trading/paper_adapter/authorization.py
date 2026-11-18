"""The owner's written authorization for ONE supervised paper-order mechanics session. Read-only here.

`config/paper_order_test_authorization.json` is written by the OWNER only (template: docs/PAPER_MECHANICS_SESSION_PLAN.md
section 11). This module never creates or edits it. It does not exist today, so every write is refused.

`check()` runs before EVERY broker write (through the session's write gate). Any reason blocks the write:
- the file is missing, unreadable, incomplete, or still holds template placeholders;
- `plan_sha256` differs from the plan file's current SHA-256 (the plan changed after approval);
- `account_ref` is not the owner-confirmed intended account, or `host` is not the paper host;
- today (America/New_York) is not `session_date`, the time is outside `window_et`, or `expires_utc` has passed;
- `authorized_utc` is in the future;
- `entry_cutoff_et` is not a time inside the window (after its start, at or before its end).
Expiry ends the permission to SEND. It cancels nothing at the broker; open orders and positions stay outstanding.

Bound settings (2026-11-16): `stop_distance_pct`, `entry_cutoff_et` and `max_quote_age_seconds` are required fields.
The session runner refuses every write unless its own settings equal them, so the authorization confirms the effective
stop distance, entry cutoff and maximum quote age (session.settings_reasons).

`entry_cutoff_reasons()` is checked for ENTRIES only: at or after the cutoff (America/New_York, on the session date,
converted with that date's time-zone rules) no new entry is sent; cleanup writes (cancels, protective stops, exits)
remain allowed until the end of the window, within the budgets and before expiry.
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
               "authorized_by", "authorized_utc", "expires_utc", "entry_cutoff_et")
NUMBER_FIELDS = ("max_qty_per_order", "max_position", "max_open_orders", "max_entry_orders", "max_cleanup_orders",
                 "max_cancels", "max_notional", "test_loss_limit", "max_unprotected_seconds", "stop_distance_pct",
                 "max_quote_age_seconds")
_WINDOW = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")
_HHMM = re.compile(r"^(\d{2}):(\d{2})$")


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


def et_time_on(day: str, hhmm: str) -> datetime:
    """HH:MM America/New_York on `day` (YYYY-MM-DD), as UTC, using that date's time-zone rules (EST or EDT)."""
    m = _HHMM.match(str(hhmm))
    if not m or not (0 <= int(m[1]) <= 23 and 0 <= int(m[2]) <= 59):
        raise ValueError(f"{hhmm!r} is not HH:MM")
    d = datetime.strptime(day, "%Y-%m-%d").date()
    return datetime.combine(d, time(int(m[1]), int(m[2])), ET).astimezone(timezone.utc)


def entry_cutoff_utc(auth: dict) -> datetime:
    """The entry cutoff as UTC; it must lie inside the window (after its start, at or before its end)."""
    cut = et_time_on(auth["session_date"], auth["entry_cutoff_et"])
    start, end = window_bounds(auth)
    if not start < cut <= end:
        raise ValueError(f"entry_cutoff_et {auth['entry_cutoff_et']} is not inside the window {auth['window_et']}")
    return cut


def entry_cutoff_reasons(auth: dict | None, now_utc: datetime, settings_cutoff: str | None) -> list[str]:
    """Reasons a NEW ENTRY may not be sent now because of the entry cutoff (empty = before the cutoff)."""
    if not settings_cutoff:
        return ["ENTRY CUTOFF UNSET: new entries blocked (fail closed)"]
    if not auth:
        return ["ENTRY CUTOFF UNVERIFIABLE: no valid written authorization"]
    if auth.get("entry_cutoff_et") != settings_cutoff:
        return [f"ENTRY CUTOFF MISMATCH: {settings_cutoff} in the settings, {auth.get('entry_cutoff_et')!r} authorized"]
    try:
        cut = entry_cutoff_utc(auth)
    except (ValueError, KeyError) as exc:
        return [f"ENTRY CUTOFF INVALID: {exc}"]
    if now_utc >= cut:
        return [f"ENTRY CUTOFF PASSED: no new entries at or after {auth['entry_cutoff_et']} ET "
                f"({cut.isoformat(timespec='seconds')}); cleanup writes stay allowed until the window ends"]
    return []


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
        entry_cutoff_utc(auth)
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
