"""Market Intelligence > Macro Event Replay (HISTORICAL REPLAY, offline, read-only).

Inputs, all local:
  * a hand-entered calendar fixture of past macro releases (dashboard/macro_calendar.json);
  * 1-minute bars already stored by `python -m trading.history` under data/history/<SYMBOL>/<feed>/<adjustment>/,
    with the feed and adjustment taken from that series' manifest.json (never assumed from a folder name);
  * bid/ask quotes, only if a series has a quotes/ folder (none is stored today), for spreads.

It makes no network request, never loads credentials and imports no broker code. It produces no signal,
recommendation or result: the price changes it shows are what the stored bars recorded around a release.

Rules
  * A release's scheduled time is America/New_York wall-clock time; it is converted with the tz database, so the
    UTC offset follows daylight saving time (EST -5, EDT -4). A wall-clock time that does not exist (spring-forward
    gap) is refused rather than guessed.
  * Bars are read only for releases inside the development period (the held-out validation and final periods are
    never shown here, matching the historical replay). A release before a series' first bar shows the gap and names
    the first available bar.
  * Missing minutes are reported, never filled. A missing bar can mean "no trades on this feed" (Alpaca creates a bar
    only when a trade printed), so it is shown as "no bar", not as lost data.
  * Spreads appear only when stored bid and ask quotes cover every minute of the window; otherwise "not available".
  * Forecast, actual and previous values are shown only if the calendar stores them; null stays blank.
"""

import csv
import json
import re
import statistics
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CALENDAR_PATH = PROJECT_ROOT / "dashboard" / "macro_calendar.json"
HISTORY_DIR = PROJECT_ROOT / "data" / "history"
SYMBOLS = ("SPY", "QQQ", "IWM")
ET = ZoneInfo("America/New_York")
BEFORE_MIN, AFTER_MIN = 30, 60          # window around the release, minutes
OFFSETS_MIN = (1, 5, 15, 30)            # recorded close this many minutes after the release
REPLAY_PERIODS = ("development",)
EVENT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ET_WALL = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
LABEL = ("HISTORICAL REPLAY · stored bars only · offline · descriptive record of what the bars show around a "
         "scheduled release; not a backtest, not a signal, not a recommendation")
MINUTE = timedelta(minutes=1)


# ----------------------------------------------------------------------------------------------- calendar

def et_to_utc(wall: str) -> datetime:
    """'YYYY-MM-DDTHH:MM' in America/New_York -> aware UTC datetime. Refuses non-existent wall times."""
    if not isinstance(wall, str) or not ET_WALL.match(wall):
        raise ValueError(f"time must be 'YYYY-MM-DDTHH:MM' (America/New_York), got {wall!r}")
    naive = datetime.fromisoformat(wall)
    local = naive.replace(tzinfo=ET)
    utc = local.astimezone(timezone.utc)
    if utc.astimezone(ET).replace(tzinfo=None) != naive:
        raise ValueError(f"{wall} does not exist in America/New_York (daylight-saving gap)")
    return utc


def load_calendar(path: Path = CALENDAR_PATH) -> dict:
    """The calendar fixture with every entry validated. Bad entries are listed in `errors`, not dropped silently."""
    out = {"path": _rel(path), "label": None, "fixture": None, "verified_against_source": None, "entries": [], "errors": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        out["errors"].append(f"calendar unreadable: {type(exc).__name__}")
        return out
    out["label"] = raw.get("_label")
    out["fixture"] = raw.get("fixture")
    out["verified_against_source"] = raw.get("verified_against_source")
    seen = set()
    for i, e in enumerate(raw.get("entries") or []):
        try:
            out["entries"].append(_entry(e, seen))
        except (ValueError, TypeError, KeyError) as exc:
            out["errors"].append(f"entry {i}: {exc}")
    out["entries"].sort(key=lambda e: e["release_utc"])
    return out


def _entry(e: dict, seen: set) -> dict:
    eid = e["id"]
    if not isinstance(eid, str) or not EVENT_ID.match(eid) or eid in seen:
        raise ValueError(f"bad or duplicate id {eid!r}")
    seen.add(eid)
    if not isinstance(e.get("release"), str) or not e["release"].strip():
        raise ValueError("release name missing")
    src = e.get("source_url")
    if not isinstance(src, str) or not src.startswith("https://"):
        raise ValueError("source_url must be an https link")
    status = e.get("status", "as_scheduled")
    if status not in ("as_scheduled", "rescheduled"):
        raise ValueError(f"status must be as_scheduled or rescheduled, got {status!r}")
    release_utc = et_to_utc(e["scheduled_et"])
    original = e.get("original_scheduled_et")
    if status == "rescheduled" and not original:
        raise ValueError("a rescheduled entry needs original_scheduled_et")
    original_utc = et_to_utc(original) if original else None
    return {
        "id": eid, "release": e["release"].strip(), "agency": e.get("agency"),
        "scheduled_et": e["scheduled_et"], "release_utc": _iso(release_utc),
        "utc_offset": _offset(release_utc), "status": status,
        "original_scheduled_et": original, "original_utc": _iso(original_utc) if original_utc else None,
        "source_url": src, "source_check": e.get("source_check"),
        # Stored values only. None stays None (shown blank); nothing is looked up or estimated.
        "forecast": e.get("forecast"), "actual": e.get("actual"), "previous": e.get("previous"),
        "note": e.get("note"),
    }


# ----------------------------------------------------------------------------------------------- stored series

def discover_series(root: Path = HISTORY_DIR, symbols=SYMBOLS) -> dict:
    """{symbol: [series...]} for every stored manifest. A symbol with nothing stored maps to []."""
    out = {}
    for sym in symbols:
        found = []
        base = root / sym
        for mf in sorted(base.glob("*/*/manifest.json")) if base.is_dir() else []:
            try:
                m = json.loads(mf.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                found.append({"symbol": sym, "dir": mf.parent, "error": f"manifest unreadable: {type(exc).__name__}"})
                continue
            found.append({
                "symbol": sym, "dir": mf.parent, "error": None,
                "manifest": _rel(mf),
                # From provenance only. A missing field is reported as not recorded, never filled from the path.
                "requested_feed": m.get("requested_feed"), "actual_feed": m.get("actual_feed"),
                "adjustment": m.get("adjustment"), "source": m.get("source"),
                "retrieved_utc": m.get("retrieved_utc"), "calendar": m.get("calendar"),
                "requested_start": m.get("start"), "requested_end": m.get("end"),
                "sessions": m.get("sessions") or {},
            })
        out[sym] = found
    return out


def _series_public(s: dict) -> dict:
    keys = ("symbol", "manifest", "requested_feed", "actual_feed", "adjustment", "source", "retrieved_utc",
            "calendar", "requested_start", "requested_end", "error")
    return {k: s.get(k) for k in keys} | {"feed_label": feed_label(s)}


def feed_label(s: dict) -> str:
    if s.get("actual_feed"):
        return str(s["actual_feed"])
    if s.get("requested_feed"):
        return f"{s['requested_feed']} (requested; served feed not recorded)"
    return "not recorded in provenance"


def _raw_files(d: Path) -> list[Path]:
    r = d / "raw"
    return sorted(r.glob("minute_all_hours_*.csv")) if r.is_dir() else []


RAW_NAME = re.compile(r"^minute_all_hours_(\d{4})-(\d{2})\.csv$")
DAY_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})\.csv$")


def replay_bounds() -> tuple:
    """[lo, hi) in UTC plus the first and last date: the America/New_York calendar days of the replayable periods.
    No bar outside it is read into a response (chart, coverage, spreads, next bar, first/last bar)."""
    from trading.experiment import PERIODS        # same period table as the experiments and the historical replay
    days = [PERIODS[p] for p in REPLAY_PERIODS]
    a, b = min(x[0] for x in days), max(x[1] for x in days)
    lo = datetime(a.year, a.month, a.day, tzinfo=ET).astimezone(timezone.utc)
    nxt = b + timedelta(days=1)
    hi = datetime(nxt.year, nxt.month, nxt.day, tzinfo=ET).astimezone(timezone.utc)
    return lo, hi, a, b


def file_days(p: Path) -> tuple | None:
    """(first, last) New York session date a stored file can hold, from its name, or None if the name is unknown.
    raw/minute_all_hours_<YYYY-MM>.csv holds the sessions of one calendar month (trading.history groups the
    sessions by session date); minute/<YYYY-MM-DD>.csv and quotes/<YYYY-MM-DD>.csv hold one session date."""
    m = RAW_NAME.match(p.name)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        nxt = date(y + (mo == 12), mo % 12 + 1, 1)
        return date(y, mo, 1), nxt - timedelta(days=1)
    m = DAY_NAME.match(p.name)
    if m:
        d = date.fromisoformat(m.group(1))
        return d, d
    return None


def eligible(p: Path) -> bool:
    """False for a file wholly outside the replayable periods: it is never opened. A file with an unknown name is
    opened, but its rows are still filtered by timestamp before any value is read."""
    span = file_days(p)
    if span is None:
        return True
    _, _, a, b = replay_bounds()
    return span[1] >= a and span[0] <= b


@lru_cache(maxsize=256)
def _read_csv(path_s: str, mtime: float, lo: datetime, hi: datetime) -> tuple:
    """Bars from one stored CSV with start in [lo, hi), as (start_utc, o, h, l, c, v) tuples sorted by time. The
    timestamp is checked first; values of rows outside [lo, hi) are never parsed. Prices are not altered."""
    rows = []
    with open(path_s, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            ts = r.get("t") or r.get("timestamp_utc")
            if not ts:
                continue
            try:
                t = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)
            except ValueError:
                continue
            if not (lo <= t < hi):
                continue
            try:
                rows.append((t, float(r.get("o") or r["open"]), float(r.get("h") or r["high"]),
                             float(r.get("l") or r["low"]), float(r.get("c") or r["close"]),
                             float(r.get("v") or r.get("volume") or 0)))
            except (KeyError, ValueError):
                continue
    rows.sort(key=lambda x: x[0])
    return tuple(rows)


def _load(p: Path) -> tuple:
    """Replayable-period bars of one stored file; a file wholly outside the periods is not opened."""
    if not eligible(p) or not p.is_file():
        return ()
    lo, hi, _, _ = replay_bounds()
    return _read_csv(str(p), p.stat().st_mtime, lo, hi)


def bar_source(s: dict) -> str:
    return "raw" if _raw_files(s["dir"]) else "minute"


def _et_days(start: datetime, end: datetime) -> list[date]:
    a, b = start.astimezone(ET).date(), (end - MINUTE).astimezone(ET).date()
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


def window_bars(s: dict, start: datetime, end: datetime) -> list[tuple]:
    """Stored bars with start in [start, end), clipped to the replayable periods. raw/ (all hours, as returned)
    when present, else minute/ (regular session only); which one is reported by bar_source()."""
    lo, hi, _, _ = replay_bounds()
    start, end = max(start, lo), min(end, hi)
    if start >= end:
        return []
    d = s["dir"]
    days = _et_days(start, end)            # files are keyed by New York session date (month or day)
    if _raw_files(d):
        files = [d / "raw" / f"minute_all_hours_{m}.csv" for m in sorted({x.strftime("%Y-%m") for x in days})]
    else:
        files = [d / "minute" / f"{x.isoformat()}.csv" for x in days]
    seen, out = set(), []
    for f in files:
        for b in _load(f):
            if start <= b[0] < end and b[0] not in seen:
                seen.add(b[0])
                out.append(b)
    out.sort(key=lambda b: b[0])
    return out


def first_last_bar(s: dict) -> tuple:
    """(first, last) bar start stored for the series inside the replayable periods, read from the files themselves.
    Files wholly outside the periods are dropped by name before any is opened; boundary files are filtered by
    timestamp, so held-out bars never surface as the first or last available bar."""
    raws = _raw_files(s["dir"])
    files = [f for f in (raws or sorted((s["dir"] / "minute").glob("*.csv"))) if eligible(f)]
    first = last = None
    for f in files:
        bars = _load(f)
        if bars:
            first = bars[0][0]
            break
    for f in reversed(files):
        bars = _load(f)
        if bars:
            last = bars[-1][0]
            break
    return first, last


# ----------------------------------------------------------------------------------------------- replay

def _period(d: date) -> str | None:
    from trading.experiment import PERIODS        # same period table as the experiments and the historical replay
    for name, (a, b) in PERIODS.items():
        if a <= d <= b:
            return name
    return None


def _phase(t: datetime, sessions_by_date: dict) -> str:
    d = t.astimezone(ET).date()
    s = sessions_by_date.get(d)
    if s is None:
        return "no session"
    if t < s.open_utc:
        return "pre-market"
    if t < s.close_utc:
        return "regular"
    return "after-hours"


def _sessions(dates) -> dict:
    from trading.sessions import sessions_between          # exchange calendar only (XNYS); no broker code
    lo, hi = min(dates), max(dates)
    return {s.date: s for s in sessions_between(lo, hi)}


def _missing_ranges(expected: list[datetime], present: set) -> list[dict]:
    ranges, cur = [], None
    for t in expected:
        if t in present:
            if cur:
                ranges.append(cur)
                cur = None
        elif cur is None:
            cur = {"from_utc": _iso(t), "to_utc": _iso(t + MINUTE), "minutes": 1}
        else:
            cur["to_utc"] = _iso(t + MINUTE)
            cur["minutes"] += 1
    if cur:
        ranges.append(cur)
    return ranges


def quotes_spread(s: dict, start: datetime, end: datetime) -> dict:
    """Bid/ask spread per minute, only when stored quotes cover every minute of [start, end) clipped to the
    replayable periods (both bounds). Quote files wholly outside the periods are never opened; inside a file the
    timestamp is checked before any bid or ask is read.

    Looks for <series>/quotes/<YYYY-MM-DD>.csv (ET date) with columns timestamp_utc, bid, ask."""
    qdir = s["dir"] / "quotes"
    if not qdir.is_dir():
        return {"available": False, "reason": "not available: no bid/ask quotes are stored for this series"}
    lo, hi, _, _ = replay_bounds()
    start, end = max(start, lo), min(end, hi)
    if start >= end:
        return {"available": False, "reason": "not available: the window is outside the replayable periods"}
    per_minute: dict = {}
    for d in _et_days(start, end):
        p = qdir / f"{d.isoformat()}.csv"
        if not eligible(p) or not p.is_file():
            continue
        with open(p, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                try:
                    t = datetime.fromisoformat(r["timestamp_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
                except (KeyError, ValueError):
                    continue
                if not (start <= t < end):
                    continue
                try:
                    bid, ask = float(r["bid"]), float(r["ask"])
                except (KeyError, ValueError):
                    continue
                if bid <= 0 or ask < bid:
                    continue
                m = t.replace(second=0, microsecond=0)
                per_minute[m] = ask - bid           # last valid quote in the minute
    expected = int((end - start) / MINUTE)
    if len(per_minute) < expected:
        return {"available": False,
                "reason": f"not available: stored quotes cover {len(per_minute)} of {expected} minutes in the window"}
    vals = [per_minute[k] for k in sorted(per_minute)]
    return {"available": True, "minutes": expected, "median": round(statistics.median(vals), 4),
            "max": round(max(vals), 4), "min": round(min(vals), 4),
            "per_minute": [{"t": _iso(k), "spread": round(v, 4)} for k, v in sorted(per_minute.items())]}


def replay_series(entry: dict, s: dict, with_bars: bool = True) -> dict:
    """One symbol series around one release: coverage, recorded price changes, bars for the chart."""
    release = _parse(entry["release_utc"])
    start, end = release - BEFORE_MIN * MINUTE, release + AFTER_MIN * MINUTE
    out = _series_public(s) | {"status": None, "reason": None}
    if s.get("error"):
        return out | {"status": "UNREADABLE", "reason": s["error"]}
    rel_date = release.astimezone(ET).date()
    period = _period(rel_date)
    out["period"] = period
    _, _, dev_start, dev_end = replay_bounds()
    if rel_date > dev_end:
        # Status only: no bar is read, and no first/last/next bar or bar source is reported.
        return out | {"status": "WITHHELD", "reason": (
            f"release date {rel_date} is in the {period or 'undefined'} period; this view replays only "
            f"{', '.join(REPLAY_PERIODS)}-period data (held-out periods are never shown)")}
    first, last = first_last_bar(s)
    out["first_available_bar_utc"] = _iso(first) if first else None
    out["last_available_bar_utc"] = _iso(last) if last else None
    out["bar_source"] = ("raw/ (all hours, bars as returned by the API)" if bar_source(s) == "raw"
                         else "minute/ (regular session only)")
    if first is None:
        return out | {"status": "NO BARS", "reason": "the series has no stored bars"}
    if end <= first:
        gap = first - release
        return out | {"status": "BEFORE DATA", "reason": (
            f"release predates the stored bars: first available bar {_iso(first)} "
            f"({first.astimezone(ET).strftime('%Y-%m-%d %H:%M')} ET), {gap.days} days "
            f"{gap.seconds // 3600} h after the release"), "gap_minutes": int(gap / MINUTE)}
    if last is not None and start > last:
        return out | {"status": "AFTER DATA", "reason": f"release is after the last stored bar {_iso(last)}"}
    if period not in REPLAY_PERIODS:      # before the development period but overlapping its first bar
        return {k: v for k, v in out.items() if k not in ("first_available_bar_utc", "last_available_bar_utc", "bar_source")} | {
            "status": "WITHHELD", "reason": f"release date {rel_date} is outside the {', '.join(REPLAY_PERIODS)} period"}

    bars = window_bars(s, start, end)
    lo, hi, _, _ = replay_bounds()
    expected = [t for t in (start + i * MINUTE for i in range(BEFORE_MIN + AFTER_MIN)) if lo <= t < hi]
    present = {b[0] for b in bars}
    sess = _sessions({t.astimezone(ET).date() for t in expected})
    phases = {}
    for t in expected:
        phases[_phase(t, sess)] = phases.get(_phase(t, sess), 0) + 1
    by_t = {b[0]: b for b in bars}
    # Reference: the last stored bar that ended at or before the release (start <= release - 1 min), inside the window.
    before = [b for b in bars if b[0] + MINUTE <= release]
    ref = before[-1] if before else None
    changes = []
    for k in OFFSETS_MIN:
        b = by_t.get(release + (k - 1) * MINUTE)          # the bar that ends k minutes after the release
        row = {"after_min": k, "bar_utc": _iso(release + (k - 1) * MINUTE), "close": b[4] if b else None,
               "change": None, "change_pct": None, "note": None}
        if b is None:
            row["note"] = "no bar (no trade printed on this feed, or not stored)"
        elif ref is None:
            row["note"] = "no reference bar before the release in the window"
        else:
            row["change"] = round(b[4] - ref[4], 4)
            row["change_pct"] = round(100 * (b[4] - ref[4]) / ref[4], 4)
        changes.append(row)
    post = [b for b in bars if release <= b[0] < release + 30 * MINUTE]
    session = sess.get(rel_date)
    sinfo = (s.get("sessions") or {}).get(rel_date.isoformat()) or {}
    status = "COMPLETE" if len(present) == len(expected) else ("NO BARS IN WINDOW" if not present else "PARTIAL")
    nxt = None
    if not present or bars[-1][0] < expected[-1]:
        later = window_bars(s, end, end + timedelta(days=4))     # nearest stored bar after the window, if any
        nxt = _iso(later[0][0]) if later else None
    out |= {
        "status": status,
        "reason": None if status == "COMPLETE" else f"{len(expected) - len(present)} of {len(expected)} minutes have no stored bar",
        "window_start_utc": _iso(start), "window_end_utc": _iso(end),
        "window_truncated_at_utc": _iso(hi) if end > hi else None,     # minutes after the development period: not shown
        "coverage": {"expected_minutes": len(expected), "present_minutes": len(present),
                     "missing_minutes": len(expected) - len(present),
                     "missing_ranges": _missing_ranges(expected, present), "minutes_by_phase": phases,
                     "first_bar_in_window_utc": _iso(bars[0][0]) if bars else None,
                     "last_bar_in_window_utc": _iso(bars[-1][0]) if bars else None,
                     "next_bar_after_window_utc": nxt},
        "session": None if session is None else {"date": rel_date.isoformat(), "open_utc": _iso(session.open_utc),
                                                 "close_utc": _iso(session.close_utc), "early_close": session.early_close,
                                                 "manifest_usable": sinfo.get("usable")},
        "release_phase": _phase(release, sess),
        "reference": None if ref is None else {"bar_utc": _iso(ref[0]), "close": ref[4]},
        "recorded_changes": changes,
        "post_release_30min": None if not post else {"high": max(b[2] for b in post), "low": min(b[3] for b in post),
                                                     "volume": sum(b[5] for b in post), "bars": len(post)},
        "spread": quotes_spread(s, start, min(end, hi)),
    }
    if with_bars:
        out["bars"] = [{"t": _iso(b[0]), "o": b[1], "h": b[2], "l": b[3], "c": b[4], "v": b[5],
                        "phase": _phase(b[0], sess)} for b in bars]
    return out


def collect(event: str | None = None, calendar_path: Path | None = None, history_root: Path | None = None,
            symbols=SYMBOLS) -> dict:
    """Payload for GET /api/market-intel[?event=<id>]. Read-only; computed per request from local files."""
    cal = load_calendar(calendar_path or CALENDAR_PATH)
    series = discover_series(history_root or HISTORY_DIR, symbols)
    events = []
    for e in cal["entries"]:
        cover = {}
        for sym in symbols:
            cover[sym] = [{k: r.get(k) for k in ("status", "reason", "feed_label", "adjustment", "retrieved_utc")}
                          | {"present": (r.get("coverage") or {}).get("present_minutes"),
                             "expected": (r.get("coverage") or {}).get("expected_minutes")}
                          for r in (replay_series(e, s, with_bars=False) for s in series[sym])]
        retrieved = sorted({c["retrieved_utc"] for v in cover.values() for c in v if c.get("retrieved_utc")})
        events.append(e | {"coverage": cover, "data_retrieved_utc": retrieved})
    payload = {
        "label": LABEL, "mode": "HISTORICAL_REPLAY", "generated_utc": _iso(datetime.now(timezone.utc)),
        "window": {"before_min": BEFORE_MIN, "after_min": AFTER_MIN, "offsets_min": list(OFFSETS_MIN)},
        "replay_periods": list(REPLAY_PERIODS),
        "calendar": {k: cal[k] for k in ("path", "label", "fixture", "verified_against_source", "errors")},
        "symbols": [{"symbol": sym, "series": [_series_public(s) for s in series[sym]],
                     "stored": bool(series[sym])} for sym in symbols],
        "events": events, "replay": None, "error": None,
        "boundary": ("Local files only: no network request, no Alpaca call, no credentials. No signals, "
                     "recommendations or results; missing minutes are shown, never filled."),
    }
    if event is not None:
        match = next((e for e in cal["entries"] if e["id"] == event), None) if EVENT_ID.match(event or "") else None
        if match is None:
            payload["error"] = "unknown event"
        else:
            payload["replay"] = {"event": match, "series": {
                sym: [replay_series(match, s) for s in series[sym]] for sym in symbols}}
    return payload


# ----------------------------------------------------------------------------------------------- helpers

def _iso(t: datetime | None) -> str | None:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _offset(t: datetime) -> str:
    off = t.astimezone(ET).utcoffset()
    h = int(off.total_seconds() // 3600)
    return f"UTC{h:+d} ({'EDT' if t.astimezone(ET).dst() else 'EST'})"


def _rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return p.name
