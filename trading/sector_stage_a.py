"""Sector-ETF Stage A: guards and analysis (spreads and feed-rank agreement only).

Candidate status: PROPOSED. The Stage A pre-registration (Decision 1: D1a-D1h, R1-R5) was approved by the owner on
2026-11-21; see research/candidates/sector_relative_strength/STAGE_A_PREREGISTRATION.md and DECISION_1_APPROVAL.md.
This module is the approved prototype (SHA-256 b95fc642...) with three additions: the Decision 2 download block,
the exact list of what an incomplete collection is missing, and a report that states why a verdict is UNDETERMINED.
No data is fetched without the separate Decision 2 approval. No held-out date and no strategy return is in scope.

It imports the project's existing, unchanged helpers read-only:
  - trading.spread_measurement.window_stats  (the SPY pilot's spread method, reused unchanged)
  - trading.spread_measurement.check_pilot_dates (refuses non-pilot, held-out and early-close dates)
  - trading.execution_feasibility.CountingHttp / RequestCapReached / et_utc
  - trading.costs BASE / STRESS / SEVERE (assumed costs, reported apart from observed spreads)
It never changes trading/alpaca_client.py (part of the frozen dry-run fingerprint).
"""

import gzip
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, time as dtime
from pathlib import Path

import pandas as pd

from trading import costs
from trading import spread_measurement as sm
from trading.execution_feasibility import ET, RequestCapReached, et_utc
from trading.spread_measurement import RESERVE_BYTES_PER_PAGE, Window, check_pilot_dates, dir_bytes, window_stats

LABEL = ("STAGE A (candidate PROPOSED; pre-registration approved 2026-11-21): sector-ETF feasibility. Observed spreads are "
         "Alpaca SIP quotes, construction undocumented (A1-A5 open), as retrieved; slippage and fees are model "
         "assumptions. The E and X quotes are used for spread calculations only: no entry-to-exit return (or any "
         "other outcome return) is computed; findings and logs carry no price level or return. Raw quotes and "
         "signal bars are retained as inputs.")

SYMBOLS = ("XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY")
DATES = ("2016-03-28", "2017-01-06", "2018-06-07", "2019-01-31", "2020-01-02", "2021-04-23")
QUOTE_FEED = "sip"
SIGNAL_FEEDS = ("sip", "iex")
ADJUSTMENT = "raw"                       # D1g

QUOTE_WINDOWS = (
    Window("E", dtime(10, 0), dtime(10, 3), 15, (dtime(10, 0), dtime(10, 1))),
    Window("X", dtime(15, 58), dtime(16, 0), 15, (dtime(15, 59), dtime(16, 0))),
)
QUOTE_WINDOW_BY_ID = {w.id: w for w in QUOTE_WINDOWS}

SIGNAL_FIRST_BAR = dtime(9, 30)          # bar start times; a bar labelled 09:59 covers 09:59:00-10:00:00
SIGNAL_LAST_BAR = dtime(9, 59)
SIGNAL_CUTOFF = dtime(10, 0)             # no bar starting at or after this is requested or stored
SIGNAL_BARS = 30

# R3: request limits. Each limit is both aggregate (whole part) and per cell.
A1_MAX_REQUESTS = 600                    # aggregate, part A1
A1_PAGE_CAP = 15                         # per date-window-ETF cell (Window.page_cap), unchanged from section 3
A2_MAX_REQUESTS = 24                     # aggregate, part A2
A2_MAX_REQUESTS_PER_CELL = 2             # per date-feed cell: HTTP GETs, pages and any rate-limit retry alike

# R2: storage. Caps are on actual bytes on disk, data files and logs together.
A1_MAX_BYTES, A1_LOG_RESERVE = 100_000_000, 1_000_000
A2_MAX_BYTES, A2_LOG_RESERVE = 2_000_000, 100_000
A2_RESERVE_BYTES = 150_000               # pre-request estimate of one stored response (saves a wasted request)
LOG_FILES = ("request_log.json", "fetch_result.json")

GATE_S_MAX_BP = 3.0                      # D1a, compared unrounded (R1)
DISPLAY_DP = 4                           # display only
CROSSCHECK_TOL_BP = 0.5 * 10 ** -DISPLAY_DP
MIN_MEASURED_WINDOWS = 10                # of 12 per ETF
MIN_AGREEMENT_DATES = 4                  # D1f
MIN_AGREEING_DATES = 4                   # D1f

# R5: keys that would carry a price level or an outcome; never allowed in any Stage A output.
FORBIDDEN_OUTPUT_KEYS = frozenset({"mid", "mid_price", "bid_price", "ask_price", "price", "entry_price",
                                   "exit_price", "return", "returns", "outcome", "outcome_return", "pnl",
                                   "gross_return", "net_return"})


# Data downloads need the owner's separate Decision 2. Fail closed: a missing or unreadable file blocks every fetch.
DECISION_2_PATH = Path(__file__).resolve().parents[1] / "research" / "candidates" / "sector_relative_strength" / \
    "DECISION_2_APPROVAL.json"


class Refused(ValueError):
    pass


def require_decision_2(path: Path | None = None) -> None:
    """Raise before any request unless the owner's Decision 2 approval file says decision 2, approved."""
    p = path or DECISION_2_PATH
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"Decision 2 (data download) not approved: {p.name} missing or unreadable "
                      f"({type(exc).__name__}); no request made") from None
    if not (isinstance(rec, dict) and rec.get("decision") == 2 and rec.get("approved") is True):
        raise Refused(f"Decision 2 (data download) not approved: {p.name} does not record decision 2 as approved; "
                      "no request made")


class CutoffBreach(RuntimeError):
    pass


class CellCapReached(RuntimeError):
    pass


class StorageCapReached(RuntimeError):
    pass


class OutcomeFieldRefused(RuntimeError):
    pass


# ---------------------------------------------------------------- guards (all raise before any request)

def check_dates(dates) -> None:
    for d in dates:
        if d not in DATES:
            raise Refused(f"{d} is not one of the 6 Stage A dates; refused")
    check_pilot_dates(tuple(dates))      # development period, XNYS session, full-length day


def check_symbols(symbols) -> None:
    for s in symbols:
        if s not in SYMBOLS:
            raise Refused(f"{s} is outside the 9 Stage A ETFs; refused (SPY is reused from the pilot, never re-fetched)")


def check_quote_window(window_id: str, start: dtime | None = None, end: dtime | None = None) -> Window:
    w = QUOTE_WINDOW_BY_ID.get(window_id)
    if w is None:
        raise Refused(f"window {window_id!r} is not E or X; refused")
    if (start, end) != (None, None) and (start, end) != (w.start, w.end):
        raise Refused(f"window {window_id} must be {w.start}-{w.end}; got {start}-{end}; refused")
    return w


def check_signal_request(start: dtime, end: dtime) -> None:
    if start != SIGNAL_FIRST_BAR:
        raise Refused(f"signal request must start at {SIGNAL_FIRST_BAR}; got {start}; refused")
    if end > SIGNAL_LAST_BAR:
        raise Refused(f"signal request end {end} is past the last signal bar {SIGNAL_LAST_BAR} "
                      f"(a bar starting at {SIGNAL_CUTOFF} contains data after the 10:00:00 cutoff); refused")


def check_bars_response(d: str, bars: dict) -> None:
    """Refuse to keep any response holding a bar that starts at or after 10:00:00 ET or a symbol outside the 9."""
    cutoff = datetime.combine(date.fromisoformat(d), SIGNAL_CUTOFF, ET)
    for sym, rows in bars.items():
        if sym not in SYMBOLS:
            raise CutoffBreach(f"{d}: response contains symbol {sym} outside the 9")
        for r in rows:
            t = datetime.fromisoformat(r["t"].replace("Z", "+00:00")).astimezone(ET)
            if t >= cutoff:
                raise CutoffBreach(f"{d} {sym}: bar at {t:%H:%M:%S} ET is at or after the 10:00:00 cutoff")


def check_no_outcome_fields(obj, where="output") -> None:
    """R5: refuse any OUTPUT (findings, analysis results, request log, fetch result) that carries a price level or a
    return. Raw source quotes and signal bars are INPUTS: they are retained as fetched and are not checked here."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_OUTPUT_KEYS:
                raise OutcomeFieldRefused(f"{where}: key {k!r} would carry a price level or outcome; refused")
            check_no_outcome_fields(v, f"{where}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            check_no_outcome_fields(v, f"{where}[{i}]")


# ---------------------------------------------------------------- R2: storage on actual bytes

def accept_bytes(out: Path, name: str, blob: bytes, max_bytes: int, keep_free: int) -> Path:
    """Write blob only if the directory's actual bytes plus len(blob) plus keep_free stay within max_bytes.
    Nothing is written otherwise. The written size is checked against len(blob)."""
    used = dir_bytes(out)
    if used + len(blob) + keep_free > max_bytes:
        raise StorageCapReached(f"{name}: {used} on disk + {len(blob)} actual + {keep_free} kept for logs "
                                f"> {max_bytes}; not stored")
    path = out / name
    path.write_bytes(blob)
    if path.stat().st_size != len(blob):
        path.unlink()
        raise StorageCapReached(f"{name}: size on disk differs from bytes produced; removed")
    return path


def write_logs(out: Path, res: dict, http_log: list, max_bytes: int) -> None:
    """Request log and result summary, checked on actual bytes. Both are written or neither."""
    check_no_outcome_fields(res, "fetch_result")           # R5: logs are outputs too
    check_no_outcome_fields(http_log, "request_log")
    res["logs_stored"] = True
    res["bytes_total_before_logs"] = dir_bytes(out)
    blobs = {LOG_FILES[0]: json.dumps(http_log, indent=1).encode(), LOG_FILES[1]: json.dumps(res, indent=1).encode()}
    used = dir_bytes(out)
    if used + sum(len(b) for b in blobs.values()) > max_bytes:
        res["logs_stored"] = False
        res["stop_reason"] = res["stop_reason"] or (f"storage cap: logs ({sum(map(len, blobs.values()))} bytes) "
                                                    f"would exceed {max_bytes}; logs not stored")
        res["run_complete"] = False
    else:
        for name, b in blobs.items():
            (out / name).write_bytes(b)
    res["bytes_total"] = dir_bytes(out)


# ---------------------------------------------------------------- R3: per-cell request limit for A2

class PerCellCap:
    """Sits between the client and CountingHttp. Counts HTTP GETs in the current cell (pages and rate-limit
    retries alike) and refuses beyond the cell's limit. alpaca_client.py is not changed."""

    def __init__(self, inner, per_cell: int = A2_MAX_REQUESTS_PER_CELL):
        self.inner, self.per_cell, self.n = inner, per_cell, 0

    def start_cell(self):
        self.n = 0

    def get(self, url, headers, params, timeout):
        if self.n >= self.per_cell:
            raise CellCapReached(f"per-cell limit of {self.per_cell} requests reached")
        self.n += 1
        return self.inner.get(url, headers=headers, params=params, timeout=timeout)


# ---------------------------------------------------------------- A1: quotes

def quote_keys(dates=DATES, symbols=SYMBOLS):
    """Date-major order, so a request-cap stop removes whole late dates evenly across the 9 ETFs."""
    return [(d, w, s) for d in dates for w in QUOTE_WINDOWS for s in symbols]


# Revision 3: a scheduled window counts as TRIED only if it was fetched and stored (fully, or up to its page cap).
# Anything else - not fetched, not requested, stopped, not stored, refused by the provider, or absent from the
# fetch record - counts as UNTRIED.
TRIED = {"ok", "INCOMPLETE COVERAGE"}


def quote_completion(fetch: dict, dates=DATES, symbols=SYMBOLS) -> dict:
    """Completion of the A1 fetch as the fetch itself recorded it. The cost gate uses this, not the analysis."""
    scheduled = [f"{d} {w.id} {s}" for d, w, s in quote_keys(dates, symbols)]
    windows = fetch.get("windows", {})
    untried = [k for k in scheduled if windows.get(k, {}).get("status") not in TRIED]
    complete = (fetch.get("run_complete") is True and fetch.get("logs_stored") is True
                and not fetch.get("stop_reason") and not fetch.get("stopped_paths") and not untried)
    return {"run_complete": complete, "scheduled": len(scheduled), "untried": untried,
            "untried_status": {k: windows.get(k, {}).get("status", "absent from the fetch record") for k in untried},
            "logs_stored": fetch.get("logs_stored") is True, "stop_reason": fetch.get("stop_reason"),
            "stopped_paths": fetch.get("stopped_paths") or {}}


def fetch_quotes(client, http, out: Path, dates=DATES, symbols=SYMBOLS, max_bytes: int = A1_MAX_BYTES,
                 reserve_per_page: int = RESERVE_BYTES_PER_PAGE, log_reserve: int = A1_LOG_RESERVE) -> dict:
    from trading.alpaca_client import AlpacaAccessError
    require_decision_2()
    check_dates(dates)
    check_symbols(symbols)
    if http.cap > A1_MAX_REQUESTS:
        raise Refused(f"A1 request cap {http.cap} exceeds {A1_MAX_REQUESTS}; refused")
    out.mkdir(parents=True, exist_ok=True)
    res = {"label": LABEL, "feed": QUOTE_FEED, "windows": {}, "stop_reason": None, "stopped_paths": {},
           "limits": {"aggregate_requests": http.cap, "pages_per_window": {w.id: w.page_cap for w in QUOTE_WINDOWS},
                      "max_bytes_actual_incl_logs": max_bytes, "kept_for_logs": log_reserve}}
    for d, w, s in quote_keys(dates, symbols):
        key = f"{d} {w.id} {s}"
        if res["stop_reason"]:
            res["windows"][key] = {"status": "NOT FETCHED", "reason": res["stop_reason"]}
            continue
        if res["stopped_paths"]:
            res["windows"][key] = {"status": "NOT REQUESTED", "reason": "quotes path stopped after an access failure"}
            continue
        used, estimate = dir_bytes(out), w.page_cap * reserve_per_page
        if used + estimate + log_reserve > max_bytes:          # estimate: avoids a request that could not be kept
            res["stop_reason"] = f"storage guard (estimate): {used} + {estimate} + {log_reserve} > {max_bytes} before {key}"
            res["windows"][key] = {"status": "NOT FETCHED", "reason": res["stop_reason"]}
            continue
        before = http.count
        try:
            r = client.get_quotes(s, et_utc(d, w.start), et_utc(d, w.end), feed=QUOTE_FEED, max_pages=w.page_cap)
        except AlpacaAccessError as exc:          # no retry; every remaining window is NOT REQUESTED
            res["stopped_paths"]["quotes"] = {"http_status": exc.status_code, "at": key}
            res["windows"][key] = {"status": "access failure", "http_status": exc.status_code, "requests": http.count - before}
            continue
        except RequestCapReached as exc:
            res["stop_reason"] = f"request cap: {exc}"
            res["windows"][key] = {"status": "STOPPED (request cap)", "reason": "aggregate cap reached inside this window; "
                                   "nothing stored", "requests": http.count - before}
            continue
        blob = gzip.compress(json.dumps(r["quotes"]).encode(), mtime=0)
        try:
            path = accept_bytes(out, f"quotes_{d}_{w.id}_{s}.json.gz", blob, max_bytes, log_reserve)
        except StorageCapReached as exc:          # authority: actual bytes, checked before the file is accepted
            res["stop_reason"] = f"storage cap (actual bytes): {exc}"
            res["windows"][key] = {"status": "NOT STORED (storage cap)", "bytes": len(blob), "requests": http.count - before}
            continue
        res["windows"][key] = {"status": "ok" if r["complete"] else "INCOMPLETE COVERAGE", "pages": r["pages"],
                               "requests": http.count - before, "quotes": len(r["quotes"]), "file": path.name,
                               "bytes": len(blob)}
    res["http_requests"] = http.count
    res["run_complete"] = not res["stop_reason"] and not res["stopped_paths"]
    write_logs(out, res, http.log, max_bytes)
    return res


def headline_exact(rows: list[dict], d: str, w: Window) -> dict:
    """Unrounded time-weighted sum of headline spreads in bp, by the same rules as window_stats (R1).
    Only the spread (ask - bid) relative to the same quote's own midpoint is formed; no price level leaves here."""
    lo, hi = pd.Timestamp(et_utc(d, w.start)), pd.Timestamp(et_utc(d, w.end))
    seen, uniq = set(), []
    for r in rows:
        k = json.dumps(r, sort_keys=True)
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    f = pd.DataFrame(uniq)
    for col in ("t", "bp", "ap", "c"):
        if col not in f:
            f[col] = float("nan")
    f["ts"] = pd.to_datetime(f["t"], utc=True, format="ISO8601", errors="coerce")
    f["b"], f["a"] = pd.to_numeric(f["bp"], errors="coerce"), pd.to_numeric(f["ap"], errors="coerce")
    bad = f.ts.isna() | f.b.isna() | f.a.isna() | (f.b < 0) | (f.a < 0) | (f.ts < lo) | (f.ts > hi)
    v = f[~bad].sort_values("ts", kind="stable").reset_index(drop=True)
    codes = v["c"].map(sm._codes)
    headline_code = codes.map(lambda t: len(t) > 0 and all(x in sm.HEADLINE_CODES for x in t))
    normal = (v.a > v.b) & (v.b != 0) & (v.a != 0) & headline_code
    dur = ((v.ts.shift(-1).fillna(hi) - v.ts).dt.total_seconds().clip(lower=0)).clip(upper=sm.STALE_S)
    rel = (v.a - v.b) / ((v.a + v.b) / 2) * 1e4
    return {"bp_seconds": float((rel[normal] * dur[normal]).sum()), "seconds": float(dur[normal].sum())}


def analyze_quotes(fetch: dict, out: Path) -> dict:
    """Per date-window-symbol spread statistics; a window is used only if fetched complete and measured."""
    per = {}
    for key, e in fetch["windows"].items():
        d, wid, s = key.split(" ")
        entry = {"fetch_status": e["status"], "stats": None, "exact": None}
        if e["status"] == "ok":
            with gzip.open(out / e["file"], "rt", encoding="utf-8") as fh:
                rows = json.load(fh)
            w = QUOTE_WINDOW_BY_ID[wid]
            st, ex = window_stats(rows, d, w), headline_exact(rows, d, w)
            if st.get("spread") and ex["seconds"] > 0:   # the exact value must reproduce the method's rounded one
                tw = ex["bp_seconds"] / ex["seconds"]
                if abs(tw - st["spread"]["bp"]["tw_mean"]) > CROSSCHECK_TOL_BP + 1e-12:
                    raise RuntimeError(f"{key}: unrounded mean {tw} disagrees with window_stats {st['spread']['bp']['tw_mean']}")
            entry["stats"], entry["exact"] = st, ex
        per[key] = entry
    check_no_outcome_fields(per, "analyze_quotes")
    return per


def _usable(e) -> bool:
    return bool(e and e["fetch_status"] == "ok" and e["stats"] and e["stats"]["measured"] and e["stats"].get("spread")
                and e["exact"] and e["exact"]["seconds"] > 0)


def cost_gate(per: dict, fetch: dict, threshold_bp: float = GATE_S_MAX_BP, min_windows: int = MIN_MEASURED_WINDOWS,
              spy_reference_bp: float | None = None) -> dict:
    """STAGE_A_PROPOSAL section 4 with R1 and R4. S = 2 x the largest daily mean half-spread, which equals the largest
    daily time-weighted mean spread in bp; computed and compared UNROUNDED. Missing windows are never padded."""
    comp = quote_completion(fetch)
    run_complete, untried = comp["run_complete"], set(comp["untried"])
    etfs = {}
    for s in SYMBOLS:
        daily, n = {}, 0
        for d in DATES:
            keys = [f"{d} {w.id} {s}" for w in QUOTE_WINDOWS]
            ws = [per[k]["exact"] for k in keys if _usable(per.get(k))]
            n += len(ws)
            if ws:
                half = sum(x["bp_seconds"] for x in ws) / sum(x["seconds"] for x in ws) / 2
                daily[d] = {"half_spread_bp_exact": half, "half_spread_bp": round(half, DISPLAY_DP), "windows_used": len(ws),
                            "day_fully_tried": not any(k in untried for k in keys)}
        S = 2 * max(v["half_spread_bp_exact"] for v in daily.values()) if daily else None
        above_days = [d for d, v in daily.items() if 2 * v["half_spread_bp_exact"] > threshold_bp]
        if above_days and (run_complete or any(daily[d]["day_fully_tried"] for d in above_days)):
            state = "ABOVE THRESHOLD"          # settled: more data can only raise S (it is a maximum)
        elif not run_complete:
            state = "UNDETERMINED (incomplete run)"
        elif n < min_windows:
            state = "INSUFFICIENT WINDOWS"
        else:
            state = "WITHIN THRESHOLD"
        shown = None if S is None else round(S, DISPLAY_DP)
        st_ = lambda e: ("absent from the fetch record" if not e else "fetched, no measurable spread"
                         if e["fetch_status"] == "ok" else e["fetch_status"])
        missing = {k: st_(per.get(k)) for d in DATES for k in (f"{d} {w.id} {s}" for w in QUOTE_WINDOWS)
                   if not _usable(per.get(k))}
        etfs[s] = {"S_bp_exact": S, "S_bp": shown, "windows_measured": n, "windows_scheduled": 2 * len(DATES),
                   "windows_not_measured": missing,
                   "state": state, "by_date": daily,
                   "display_rounds_to_threshold": bool(S is not None and S > threshold_bp and shown <= threshold_bp),
                   "relative_to_spy": None if S is None or not spy_reference_bp else round(S / spy_reference_bp, 3)}
    states = {v["state"] for v in etfs.values()}
    verdict = ("NOT ESTABLISHED (cost)" if "ABOVE THRESHOLD" in states
               else "NOT CONTRADICTED" if states == {"WITHIN THRESHOLD"} else "UNDETERMINED")
    g = {"verdict": verdict, "threshold_bp": threshold_bp, "comparison": "unrounded S > threshold fails; S == threshold passes",
         "min_windows": min_windows, "run_complete": run_complete, "completion": comp, "etfs": etfs, "universe_changed": False,
         "observed": "S per ETF from quotes (provisional; A1-A5 open)",
         "assumed_not_measured": {t.name: {"slippage_bp_per_side": t.slippage_bp, "sell_fee_bp": t.sell_fee_bp}
                                  for t in (costs.BASE, costs.STRESS, costs.SEVERE)},
         "planning_total_stress_bp": {s: None if v["S_bp_exact"] is None else
                                      round(v["S_bp_exact"] + 2 * costs.STRESS.slippage_bp + costs.STRESS.sell_fee_bp, DISPLAY_DP)
                                      for s, v in etfs.items()},
         "planning_note": "observed S plus ASSUMED slippage and fee; arithmetic for planning, not a measured cost"}
    check_no_outcome_fields(g, "cost_gate")
    return g


# ---------------------------------------------------------------- A2: signal-window bars, two feeds

def fetch_signal_bars(client, http, out: Path, dates=DATES, max_bytes: int = A2_MAX_BYTES,
                      reserve_bytes: int = A2_RESERVE_BYTES, log_reserve: int = A2_LOG_RESERVE) -> dict:
    from trading.alpaca_client import AlpacaAccessError
    require_decision_2()
    check_dates(dates)
    check_signal_request(SIGNAL_FIRST_BAR, SIGNAL_LAST_BAR)
    if http.cap > A2_MAX_REQUESTS:
        raise Refused(f"A2 request cap {http.cap} exceeds {A2_MAX_REQUESTS}; refused")
    cell = getattr(client, "_http", None)
    if not isinstance(cell, PerCellCap) or cell.inner is not http or cell.per_cell > A2_MAX_REQUESTS_PER_CELL:
        raise Refused(f"A2 client must route through PerCellCap(per_cell<={A2_MAX_REQUESTS_PER_CELL}) around the counter; refused")
    out.mkdir(parents=True, exist_ok=True)
    res = {"label": LABEL, "adjustment": ADJUSTMENT, "requests": {}, "stop_reason": None,
           "limits": {"aggregate_requests": http.cap, "requests_per_date_feed": cell.per_cell,
                      "max_bytes_actual_incl_logs": max_bytes, "kept_for_logs": log_reserve}}
    for d in dates:
        for feed in SIGNAL_FEEDS:
            key = f"{d} {feed}"
            if res["stop_reason"]:
                res["requests"][key] = {"status": "NOT FETCHED", "reason": res["stop_reason"]}
                continue
            if dir_bytes(out) + reserve_bytes + log_reserve > max_bytes:   # estimate only
                res["stop_reason"] = f"storage guard (estimate) before {key}"
                res["requests"][key] = {"status": "NOT FETCHED", "reason": res["stop_reason"]}
                continue
            before = http.count
            cell.start_cell()
            try:
                r = client.get_bars_multi(list(SYMBOLS), "1Min", et_utc(d, SIGNAL_FIRST_BAR), et_utc(d, SIGNAL_LAST_BAR),
                                          feed=feed, adjustment=ADJUSTMENT)
            except AlpacaAccessError as exc:      # e.g. IEX history not served for an early year
                res["requests"][key] = {"status": "UNAVAILABLE", "http_status": exc.status_code, "requests": http.count - before}
                continue
            except CellCapReached:                # this cell only; the run goes on to the next cell
                res["requests"][key] = {"status": "INCOMPLETE (per-cell limit)", "requests": http.count - before,
                                        "stored": False}
                continue
            except RequestCapReached as exc:
                res["stop_reason"] = f"request cap: {exc}"
                res["requests"][key] = {"status": "STOPPED (request cap)", "reason": "aggregate cap; nothing stored"}
                continue
            try:
                check_bars_response(d, r["bars"])
            except CutoffBreach as exc:
                res["requests"][key] = {"status": "REFUSED (cutoff)", "reason": str(exc), "stored": False}
                continue
            blob = json.dumps(r["bars"]).encode()
            try:
                path = accept_bytes(out, f"bars_{d}_{feed}.json", blob, max_bytes, log_reserve)
            except StorageCapReached as exc:
                res["stop_reason"] = f"storage cap (actual bytes): {exc}"
                res["requests"][key] = {"status": "NOT STORED (storage cap)", "bytes": len(blob)}
                continue
            res["requests"][key] = {"status": "ok", "pages": r["pages"], "requests": http.count - before,
                                    "file": path.name, "bytes": len(blob)}
    res["http_requests"] = http.count
    res["run_complete"] = not res["stop_reason"]
    write_logs(out, res, http.log, max_bytes)
    return res


def ranks(d: str, bars: dict) -> dict:
    """Signal-window change close(09:59) / open(09:30) - 1, used only to rank; an ETF without all 30 bars has no rank.
    Every bar here ends by 10:00:00, before the entry window opens: this is the signal, not an outcome."""
    expected = {datetime.combine(date.fromisoformat(d), dtime(9, 30 + i), ET) for i in range(SIGNAL_BARS)}
    out = {}
    for s in SYMBOLS:
        rows = {datetime.fromisoformat(r["t"].replace("Z", "+00:00")).astimezone(ET): r for r in bars.get(s, [])}
        if set(rows) != expected:
            out[s] = None
            continue
        first, last = rows[min(expected)], rows[max(expected)]
        out[s] = last["c"] / first["o"] - 1
    return out


def leader(r: dict):
    if any(v is None for v in r.values()):
        return None, "no trade: an ETF lacks 30 bars"
    best = max(r.values())
    top = [s for s, v in r.items() if v == best]
    return (top[0], "ok") if len(top) == 1 else (None, "tie for first")


A2_NOT_ATTEMPTED = {"NOT FETCHED", "STOPPED (request cap)", "NOT STORED (storage cap)"}


def leader_agreement(fetch: dict, out: Path) -> dict:
    per_date = {}
    for d in DATES:
        row = {}
        for feed in SIGNAL_FEEDS:
            e = fetch["requests"].get(f"{d} {feed}", {"status": "NOT FETCHED"})
            if e.get("status") != "ok":
                row[feed] = {"status": e.get("status"), "leader": None, "complete_etfs": 0}
                continue
            r = ranks(d, json.loads((out / e["file"]).read_text(encoding="utf-8")))
            ld, why = leader(r)
            row[feed] = {"status": "ok", "leader": ld, "why": why, "complete_etfs": sum(v is not None for v in r.values())}
        both = all(row[f]["status"] == "ok" and row[f]["complete_etfs"] == len(SYMBOLS) for f in SIGNAL_FEEDS)
        row["measurable"] = both
        row["agree"] = both and row["sip"]["leader"] is not None and row["sip"]["leader"] == row["iex"]["leader"]
        row["fully_attempted"] = all(row[f]["status"] not in A2_NOT_ATTEMPTED for f in SIGNAL_FEEDS)
        per_date[d] = row
    m = sum(per_date[d]["measurable"] for d in DATES)
    agree = sum(per_date[d]["agree"] for d in DATES)
    open_ = sum(not per_date[d]["fully_attempted"] for d in DATES)     # dates the run never finished trying
    run_complete = bool(fetch.get("run_complete")) and open_ == 0
    if run_complete:
        verdict = ("UNDETERMINED" if m < MIN_AGREEMENT_DATES
                   else "NOT RUNNABLE LIVE AS SPECIFIED" if agree < MIN_AGREEING_DATES else "NOT CONTRADICTED")
    else:                                   # R4: an incomplete run never gives a favourable verdict
        verdict = ("UNDETERMINED" if m + open_ < MIN_AGREEMENT_DATES
                   else "NOT RUNNABLE LIVE AS SPECIFIED" if agree + open_ < MIN_AGREEING_DATES
                   else "UNDETERMINED (incomplete run)")
    g = {"verdict": verdict, "run_complete": run_complete, "measurable_dates": m, "agreeing_dates": agree,
         "logs_stored": fetch.get("logs_stored") is True, "stop_reason": fetch.get("stop_reason"),
         "dates_not_fully_attempted": open_, "per_date": per_date,
         "iex_complete_share": {d: per_date[d]["iex"]["complete_etfs"] / len(SYMBOLS) for d in DATES},
         "note": "signal-window ranks only; no bar after 10:00:00 ET exists in this data, so no outcome can be computed"}
    check_no_outcome_fields(g, "leader_agreement")
    return g


# ---------------------------------------------------------------- report: every UNDETERMINED verdict states why

def _listed(items: dict) -> str:
    """{'2021-04-23 X XLY': 'access failure'} -> '2021-04-23 X XLY, access failure' (all of them, in order)."""
    return "; ".join(f"{k}, {str(v).lower()}" for k, v in items.items())


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _run_reasons(rec: dict) -> list[str]:
    r, stop = [], rec.get("stop_reason") or ""
    if not rec.get("logs_stored"):
        r.append("logs not stored" + (f" ({stop.replace('; logs not stored', '')})" if "logs not stored" in stop else ""))
    if stop and "logs not stored" not in stop:
        r.append(f"run stopped: {stop}")
    for path, x in (rec.get("stopped_paths") or {}).items():
        r.append(f"{path} path stopped after an access failure (HTTP {x.get('http_status')} at {x.get('at')})")
    return r


def gate_reasons(gate: dict, symbol: str | None = None) -> list[str]:
    """Why the cost gate (or one ETF) is undetermined: run-level reasons, then each untried window with its recorded
    status, then each ETF short of the minimum measured windows with the windows it lacks."""
    comp = gate["completion"]
    reasons = [] if gate["run_complete"] else _run_reasons(comp)
    untried = {k: v for k, v in comp.get("untried_status", {}).items() if symbol is None or k.endswith(f" {symbol}")}
    if untried:
        reasons.append(f"{_plural(len(untried), 'scheduled window')} untried ({_listed(untried)})")
    for s, e in gate["etfs"].items():
        if (symbol is None or s == symbol) and e["state"] == "INSUFFICIENT WINDOWS":
            reasons.append(f"{s}: {e['windows_measured']} of {e['windows_scheduled']} windows measured (minimum "
                           f"{gate['min_windows']}); not measured: {_listed(e['windows_not_measured'])}")
    return reasons or ["no reason recorded (treat as incomplete)"]


def agreement_reasons(agr: dict) -> list[str]:
    reasons = [] if agr["run_complete"] else _run_reasons(agr)
    open_ = {d: r for d, r in agr["per_date"].items() if not r["fully_attempted"]}
    if open_:
        reasons.append(f"{_plural(len(open_), 'date')} not fully attempted ("
                       + "; ".join(f"{d}: " + ", ".join(f"{f} {r[f]['status']}" for f in SIGNAL_FEEDS)
                                   for d, r in open_.items()) + ")")
    unmeasured = {d: r for d, r in agr["per_date"].items() if r["fully_attempted"] and not r["measurable"]}
    if agr["measurable_dates"] < MIN_AGREEMENT_DATES:
        reasons.append(f"{agr['measurable_dates']} of {len(DATES)} dates measurable (minimum {MIN_AGREEMENT_DATES})")
    if unmeasured:
        reasons.append("not measurable: " + "; ".join(
            f"{d}: " + ", ".join(f"{f} {r[f]['status'] if r[f]['status'] != 'ok' else str(r[f]['complete_etfs']) + ' of ' + str(len(SYMBOLS)) + ' ETFs with 30 bars'}"
                                 for f in SIGNAL_FEEDS) for d, r in unmeasured.items()))
    return reasons or ["no reason recorded (treat as incomplete)"]


def _with_reasons(verdict: str, reasons: list[str]) -> str:
    return f"{verdict}: {'; '.join(reasons)}" if verdict.startswith("UNDETERMINED") else verdict


def report(gate: dict, agreement: dict) -> str:
    """Plain-text Stage A report. Every UNDETERMINED verdict, overall and per ETF, carries its reason inline."""
    lines = [LABEL, "",
             f"Cost gate (A1, S <= {gate['threshold_bp']} bp, unrounded): {_with_reasons(gate['verdict'], gate_reasons(gate))}"]
    for s, e in gate["etfs"].items():
        shown = "n/a" if e["S_bp"] is None else f"{e['S_bp']:.{DISPLAY_DP}f} bp"
        state = _with_reasons(e["state"], gate_reasons(gate, s)) if e["state"].startswith("UNDETERMINED") else e["state"]
        lines.append(f"  {s}  S {shown}  windows {e['windows_measured']}/{e['windows_scheduled']}  {state}")
    lines += ["", f"Feed-rank agreement (A2, SIP vs IEX leader): {_with_reasons(agreement['verdict'], agreement_reasons(agreement))}",
              f"  measurable dates {agreement['measurable_dates']} of {len(DATES)}, agreeing {agreement['agreeing_dates']} "
              f"(minimum {MIN_AGREEMENT_DATES} and {MIN_AGREEING_DATES})"]
    for d, r in agreement["per_date"].items():
        lines.append(f"  {d}  " + "  ".join(f"{f} {r[f]['status']} leader {r[f]['leader'] or '-'}" for f in SIGNAL_FEEDS)
                     + ("  AGREE" if r["agree"] else ""))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- one Stage A collection (needs Decision 2)
# Usage:  python -m trading.sector_stage_a plan      (offline: prints what one collection would request)
#         python -m trading.sector_stage_a collect   (refuses without the owner's Decision 2 approval file)

PREREG_REL = "research/candidates/sector_relative_strength/STAGE_A_PREREGISTRATION.md"
PREREG_SHA256 = "f680b0da1fa64303c198a9e8eb5cfa6876db247c9b44014e60e1c573098dff14"   # approved 2026-11-21
OUT_ROOT = sm.OUT_ROOT                                   # data/feasibility/ (git-ignored)
OUT_PREFIX = "sector_stage_a_"
TOTAL_MAX_REQUESTS = A1_MAX_REQUESTS + A2_MAX_REQUESTS   # 624
TOTAL_MAX_BYTES = A1_MAX_BYTES + A2_MAX_BYTES            # 102 MB, raw data, logs and findings together
MAX_COST_USD = 0                                         # only free historical-data endpoints, data host, GET
FREE_ENDPOINTS = ("https://data.alpaca.markets/v2/stocks/quotes", "https://data.alpaca.markets/v2/stocks/bars")
EXIT_REFUSED, EXIT_NO_CREDENTIALS = 4, 2


class FreeEndpointsOnly:
    """Sits under the request counters: refuses (before sending) any URL other than the two free historical
    endpoints on the data host, so nothing billable, nothing on the paper host and no account call is possible."""

    def __init__(self, inner):
        self.inner = inner

    def get(self, url, headers, params, timeout):
        if url not in FREE_ENDPOINTS:
            raise Refused(f"{url} is not one of the Stage A free data endpoints; not sent")
        return self.inner.get(url, headers=headers, params=params, timeout=timeout)


def collection_plan() -> dict:
    return {"label": LABEL, "command": "python -m trading.sector_stage_a collect", "runs": "once",
            "requires": [f"{DECISION_2_PATH.relative_to(sm.PROJECT_ROOT).as_posix()}: decision 2, approved true (owner only)",
                         f"{PREREG_REL} committed, unchanged, SHA-256 {PREREG_SHA256}",
                         f"no earlier {OUT_PREFIX}* folder in data/feasibility/", "APCA keys in .env or environment"],
            "symbols": list(SYMBOLS), "dates": list(DATES),
            "A1_quotes": {"feed": QUOTE_FEED, "windows_et": {w.id: f"{w.start:%H:%M}-{w.end:%H:%M}" for w in QUOTE_WINDOWS},
                          "cells": len(DATES) * len(QUOTE_WINDOWS) * len(SYMBOLS), "pages_per_cell": A1_PAGE_CAP,
                          "max_requests": A1_MAX_REQUESTS, "max_bytes": A1_MAX_BYTES, "kept_for_logs": A1_LOG_RESERVE},
            "A2_signal_bars": {"feeds": list(SIGNAL_FEEDS), "bars_et": f"{SIGNAL_FIRST_BAR:%H:%M}-{SIGNAL_LAST_BAR:%H:%M}",
                               "adjustment": ADJUSTMENT, "cells": len(DATES) * len(SIGNAL_FEEDS),
                               "requests_per_cell": A2_MAX_REQUESTS_PER_CELL, "max_requests": A2_MAX_REQUESTS,
                               "max_bytes": A2_MAX_BYTES, "kept_for_logs": A2_LOG_RESERVE},
            "total": {"max_requests": TOTAL_MAX_REQUESTS, "max_bytes": TOTAL_MAX_BYTES, "max_cost_usd": MAX_COST_USD,
                      "endpoints": list(FREE_ENDPOINTS), "min_gap_s": sm.MIN_GAP_S},
            "output": f"data/feasibility/{OUT_PREFIX}<UTC time>/ (a1/, a2/, findings.json, REPORT.txt)"}


def preflight(root: Path | None = None) -> dict:
    """Every check that must pass before credentials are read or any request is made. Raises Refused."""
    root = root or sm.PROJECT_ROOT
    require_decision_2()
    try:
        gate = sm.plan_gate(root, PREREG_REL)
    except sm.PlanNotCommitted as exc:
        raise Refused(str(exc)) from None
    if gate["plan_sha256"] != PREREG_SHA256:
        raise Refused(f"{PREREG_REL} hash {gate['plan_sha256'][:16]}... is not the approved {PREREG_SHA256[:16]}...")
    earlier = sorted(p.name for p in OUT_ROOT.glob(OUT_PREFIX + "*")) if OUT_ROOT.exists() else []
    if earlier:
        raise Refused(f"Stage A runs once; an earlier collection exists ({', '.join(earlier)})")
    return gate


def collect(out: Path, session, key: str, secret: str, gap: float = sm.MIN_GAP_S, gate: dict | None = None) -> dict:
    """A1 then A2, each behind its own counter (600 and 24) on top of FreeEndpointsOnly. Writes findings and REPORT."""
    from trading.alpaca_client import ReadOnlyAlpacaClient
    from trading.execution_feasibility import CountingHttp
    require_decision_2()
    free = session if isinstance(session, FreeEndpointsOnly) else FreeEndpointsOnly(session)
    h1 = CountingHttp(free, cap=A1_MAX_REQUESTS, gap=gap)
    a1 = fetch_quotes(ReadOnlyAlpacaClient(key, secret, http=h1), h1, out / "a1")
    h2 = CountingHttp(free, cap=A2_MAX_REQUESTS, gap=gap)
    a2 = fetch_signal_bars(ReadOnlyAlpacaClient(key, secret, http=PerCellCap(h2)), h2, out / "a2")
    g, agr = cost_gate(analyze_quotes(a1, out / "a1"), a1), leader_agreement(a2, out / "a2")
    findings = {"label": LABEL, "preregistration": gate, "http_requests": {"A1": h1.count, "A2": h2.count,
                "total": h1.count + h2.count, "cap": TOTAL_MAX_REQUESTS}, "cost_gate": g, "leader_agreement": agr}
    check_no_outcome_fields(findings, "findings")
    accept_bytes(out, "findings.json", json.dumps(findings, indent=1, default=str).encode(), TOTAL_MAX_BYTES, 0)
    accept_bytes(out, "REPORT.txt", report(g, agr).encode(), TOTAL_MAX_BYTES, 0)
    findings["bytes_total"] = dir_bytes(out)
    return findings


def main(argv=None) -> int:
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["plan"]:
        print(json.dumps(collection_plan(), indent=1))
        return 0
    if argv != ["collect"]:
        print("usage: python -m trading.sector_stage_a plan | collect")
        return 1
    try:
        gate = preflight()
    except Refused as exc:
        print(f"REFUSED: {exc}")
        return EXIT_REFUSED
    import requests
    from datetime import timezone
    from trading.alpaca_client import MissingCredentials, load_credentials
    try:
        key, secret = load_credentials()
    except MissingCredentials as exc:
        print(str(exc))
        return EXIT_NO_CREDENTIALS
    out = OUT_ROOT / (OUT_PREFIX + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    f = collect(out, requests.Session(), key, secret, gate=gate)
    print(json.dumps({"out": str(out.relative_to(sm.PROJECT_ROOT)), "http_requests": f["http_requests"],
                      "bytes_total": f["bytes_total"]}, indent=1))
    print((out / "REPORT.txt").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
