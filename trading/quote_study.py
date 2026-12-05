"""Recent SPY quote study (feasibility/spread_measurement/QUOTE_STUDY_PLAN.md; owner Q1+Q2 2026-12-04).

QUOTE OBSERVATIONS only: displayed bids and asks as returned by Alpaca. Not fills, not modeled slippage, not paper
fills; live delivery latency is not measured. GET to one data endpoint, capped, $0. Nothing is scheduled.

    python -m trading.quote_study plan                     # offline: the fixed design
    python -m trading.quote_study collect --date 2026-12-07  # needs the owner's Q3 approval file (refuses otherwise)
    python -m trading.quote_study summary                  # offline: report over collected sessions
"""

import gzip
import json
import math
import re
import sys
from fractions import Fraction
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

from trading.execution_feasibility import ET, CountingHttp, RequestCapReached
from trading.spread_measurement import PlanNotCommitted, dir_bytes, plan_gate

ROOT = Path(__file__).resolve().parent.parent
OUT_ROOT = ROOT / "data" / "feasibility"
PLAN_REL = "feasibility/spread_measurement/QUOTE_STUDY_PLAN.md"
APPROVAL = ROOT / "feasibility" / "spread_measurement" / "QUOTE_STUDY_APPROVAL.json"
SYMBOL = "SPY"
DATES = ("2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11",
         "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18")
TIMES = ("09:45", "10:01", "10:30", "12:00", "14:00", "15:30", "15:58")
FEEDS = ("sip", "iex")
BEFORE_S, AFTER_S = 10, 50
PAGES_PER_CELL, SESSION_CAP, STUDY_CAP = 5, 70, 700
MAX_BYTES = 100_000_000
COMPLETION_RESERVE = 200_000                      # bound on result.json + request log (test-checked)
MAX_AGE_S = 5.0                                   # the paper adapter's max_quote_age_seconds
READY_AFTER = dtime(16, 20)                       # SIP 15-minute delay + 5 minutes
MIN_GAP_S = 0.4
RESERVED_END = date(2026, 10, 30)
LABEL = ("QUOTE OBSERVATION: SPY bid/ask as returned by Alpaca (feeds sip and iex). Not fills; modeled slippage "
         "(trading/costs.py) and paper fills are separate and not measured here; live delivery latency is not measured. "
         "Age = scheduled time minus the quote's own timestamp (Alpaca's clock, semantics A1-A3 unconfirmed).")
EXIT_REFUSED, EXIT_NO_KEYS = 4, 2


class Refused(Exception):
    pass


def at(d: str, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(date.fromisoformat(d), dtime(h, m), ET).astimezone(timezone.utc)


def _z(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _spread(bid: float, ask: float) -> dict:
    return {"cents": round((ask - bid) * 100, 6), "bp": (ask - bid) / ((ask + bid) / 2) * 1e4}


# The paper adapter's price and size checks (trading/paper_adapter/quotes.py parse + check), mirrored because
# top-level trading modules must not import the order adapter (tests/test_paper_adapter.py); a test asserts both
# agree. One deliberate difference: the adapter truncates stamps to microseconds; here every comparison (order,
# cutoff at T, age) uses the stamp's full precision, so 1 ns after T is excluded and 5 s + 1 ns is stale.
_FRACTION = re.compile(r"^(.*T\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
MAX_STAMP_CHARS = 64                                  # provider stamps stored in result.json are cut to this length


def stamp_s(s) -> Fraction:
    """Exact seconds since the epoch from an RFC 3339 stamp with a zone, at full precision (no truncation)."""
    if not isinstance(s, str):
        raise ValueError("timestamp missing")
    m = _FRACTION.match(s.strip())
    if not m:
        raise ValueError(f"timestamp {s[:MAX_STAMP_CHARS]!r} is not RFC 3339 with a time zone")
    base = datetime.fromisoformat(m[1] + ("+00:00" if m[3] == "Z" else m[3]))
    frac = Fraction(int(m[2][1:]), 10 ** (len(m[2]) - 1)) if m[2] else Fraction(0)
    return Fraction((base - _EPOCH) // timedelta(seconds=1)) + frac


def secs(T: datetime) -> Fraction:
    return Fraction((T - _EPOCH) // timedelta(microseconds=1), 10 ** 6)


def _num(x) -> float | None:
    return None if isinstance(x, bool) or not isinstance(x, (int, float)) else float(x)


def validate(r, T_s: Fraction) -> tuple[dict | None, str | None]:
    """(prices, None) if the record passes every adapter check at exact time T_s, else (None, the one reason)."""
    if not isinstance(r, dict):
        return None, "INCOMPLETE QUOTE"
    try:
        t = stamp_s(r.get("t"))
    except ValueError:
        return None, "TIMESTAMP INVALID"
    v = {k: _num(r.get(k)) for k in ("bp", "ap", "bs", "as")}
    if any(x is None or not x > 0 for x in v.values()):
        return None, "INCOMPLETE QUOTE"
    if not v["bp"] < v["ap"]:
        return None, "LOCKED" if v["bp"] == v["ap"] else "CROSSED"
    if T_s - t > Fraction(MAX_AGE_S):                       # exactly 5 s passes, as in the adapter
        return None, "STALE (> 5 s)"
    return {"bid": v["bp"], "ask": v["ap"]}, None


def _stamps(records: list) -> list:
    out = []
    for r in records:
        try:
            out.append(stamp_s(r.get("t") if isinstance(r, dict) else None))
        except ValueError:
            out.append(None)
    return out


def _shown(r) -> str | None:
    t = r.get("t") if isinstance(r, dict) else None
    return t[:MAX_STAMP_CHARS] if isinstance(t, str) else None


# ---------------------------------------------------------------- the two metrics (pure; tested offline)

def point_in_time(records: list[dict], T: datetime, complete: bool) -> dict:
    """Newest record stamped at or before T, validated with the paper adapter's checks (plan section 3)."""
    # Records arrive sorted ascending (sort=asc). The candidate is the last record returned before the first one
    # stamped after T, so equal stamps resolve to the last returned and an unreadable stamp there is not skipped.
    Ts, stamps, last_t = secs(T), _stamps(records), None
    for t in stamps:
        if t is not None and last_t is not None and t < last_t:
            return {"usable": False, "reason": "TIMESTAMP INVALID", "detail": "records not in ascending order"}
        last_t = t if t is not None else last_t
    first_after = next((i for i, t in enumerate(stamps) if t is not None and t > Ts), None)
    if not (complete or first_after is not None):
        return {"usable": False, "reason": "INCOMPLETE (coverage)"}
    k = (len(records) if first_after is None else first_after) - 1
    if k < 0:
        return {"usable": False, "reason": "NO RECORD AT OR BEFORE T"}
    t, r = stamps[k], records[k]
    if t is None:
        return {"usable": False, "reason": "TIMESTAMP INVALID", "stamp": _shown(r)}
    p, reason = validate(r, Ts)
    out = {"stamp": _shown(r), "age_s": round(float(Ts - t), 9)}
    if reason:
        return {**out, "usable": False, "reason": reason}
    return {**out, "usable": True, **p, **_spread(p["bid"], p["ask"])}


def time_weighted(records: list[dict], T: datetime, complete: bool) -> dict:
    """Step-wise spread over [T, T + 50 s], valid intervals only (plan section 4)."""
    if not complete:
        return {"reported": False, "reason": "INCOMPLETE (page cap)"}
    Ts = secs(T)
    end = Ts + AFTER_S
    pts = sorted(((t, i, r) for i, (t, r) in enumerate(zip(_stamps(records), records)) if t is not None),
                 key=lambda x: (x[0], x[1]))
    before = [p for p in pts if p[0] <= Ts]
    seq = ([(Ts, before[-1][0], before[-1][2])] if before else []) + [(t, t, r) for t, _, r in pts if Ts < t < end]
    valid_s, weighted = Fraction(0), 0.0
    for k, (t0, own, r) in enumerate(seq):
        t1 = seq[k + 1][0] if k + 1 < len(seq) else end
        p, reason = validate(r, own)                         # structure only (prices, sizes, bid < ask), not age
        if not reason and t1 > t0:
            valid_s += t1 - t0
            weighted += float(t1 - t0) * _spread(p["bid"], p["ask"])["bp"]
    return {"reported": valid_s > 0, "valid_share": float(valid_s / AFTER_S),
            "mean_bp": weighted / float(valid_s) if valid_s else None,
            "reason": None if valid_s else "NO VALID INTERVAL"}


def nearest_rank(values: list[float], p: float) -> float | None:
    v = sorted(values)
    return v[max(1, math.ceil(p / 100 * len(v))) - 1] if v else None


# ---------------------------------------------------------------- collection

def gates(d: str, now: datetime, root: Path = ROOT, approval: Path = APPROVAL) -> dict:
    if d not in DATES:
        raise Refused(f"{d} is not one of the 10 fixed sessions")
    if date.fromisoformat(d) <= RESERVED_END:
        raise Refused(f"{d} is on or before the reserved-period end")
    if now < at(d, "16:20"):
        raise Refused(f"too early: {d} may be collected from 16:20 ET that day")
    if (root / "data" / "feasibility" / f"quote_study_{d}").exists():
        raise Refused(f"{d} was already collected (one run per session)")
    try:
        a = json.loads(approval.read_text("utf-8"))
    except (OSError, ValueError):
        raise Refused("no owner approval for the collection (QUOTE_STUDY_APPROVAL.json, decision Q3)") from None
    if a.get("decision") != "Q3" or a.get("approved") is not True:
        raise Refused("the approval file does not record decision Q3 as approved")
    try:
        return plan_gate(root, PLAN_REL)
    except PlanNotCommitted as e:
        raise Refused(str(e)) from None


def used_so_far(out_root: Path) -> int:
    n = 0
    for p in out_root.glob("quote_study_*"):
        try:
            n += json.loads((p / "result.json").read_text("utf-8"))["http_requests"]
        except (OSError, ValueError, KeyError):
            n += SESSION_CAP                                     # no record: assume the session cap was used
    return n


def _encode(obj) -> bytes:
    return json.dumps(obj, indent=1, default=str).encode("utf-8")


def collect(d: str, client, http: CountingHttp, out_root: Path = OUT_ROOT, gate: dict | None = None) -> dict:
    """One session. Every file's exact bytes are checked against MAX_BYTES (all study folders) before it is written,
    and quote files leave COMPLETION_RESERVE free for the bounded result.json and request log."""
    out = out_root / f"quote_study_{d}"
    out.mkdir(parents=True)

    def free() -> int:
        return MAX_BYTES - sum(dir_bytes(p) for p in out_root.glob("quote_study_*"))

    cells, stop = {}, None
    for hhmm in TIMES:
        T = at(d, hhmm)
        for feed in FEEDS:
            key = f"{hhmm} {feed}"
            if stop:
                cells[key] = {"pit": {"usable": False, "reason": "NOT REQUESTED (cap)"}}
                continue
            before = http.count
            try:
                r = client.get_quotes(SYMBOL, _z(T - timedelta(seconds=BEFORE_S)), _z(T + timedelta(seconds=AFTER_S)),
                                      feed=feed, max_pages=PAGES_PER_CELL)
            except RequestCapReached:
                stop = "request cap"
                cells[key] = {"pit": {"usable": False, "reason": "INCOMPLETE (coverage)" if http.count > before
                                      else "NOT REQUESTED (cap)"}}       # cap hit after some pages of this cell
                continue
            except Exception as e:                               # a refusal is recorded, never retried here
                code = getattr(e, "status_code", None)
                cells[key] = {"pit": {"usable": False, "reason": f"REFUSED (HTTP {code})" if code else
                                      f"REFUSED ({type(e).__name__})"}}
                continue
            blob = gzip.compress(json.dumps(r["quotes"]).encode())
            raw = f"quotes_{hhmm.replace(':', '')}_{feed}.json.gz"
            if len(blob) + COMPLETION_RESERVE > free():
                stop = "storage cap"
                cells[key] = {"pit": {"usable": False, "reason": "NOT STORED (storage cap)"}}
                continue
            (out / raw).write_bytes(blob)
            cells[key] = {"pages": r["pages"], "complete": r["complete"], "records": len(r["quotes"]), "file": raw,
                          "pit": point_in_time(r["quotes"], T, r["complete"]),
                          "tw": time_weighted(r["quotes"], T, r["complete"])}
    res = {"label": LABEL, "date": d, "symbol": SYMBOL, "times_et": TIMES, "feeds": FEEDS,
           "window_s": [-BEFORE_S, AFTER_S], "http_requests": http.count, "stop_reason": stop, "plan_gate": gate,
           "cells": cells}
    log = _encode(http.log)
    for log_stored in (True, False):                             # the log is dropped first if both cannot fit
        res["log_stored"] = log_stored
        res["session_complete"] = stop is None and log_stored
        body = _encode(res)
        if len(body) + (len(log) if log_stored else 0) <= free():
            if log_stored:
                (out / "request_log.json").write_bytes(log)
            (out / "result.json").write_bytes(body)
            res["result_stored"] = True
            return res
    res["result_stored"] = False                                 # nothing fits: the folder counts as a crashed run
    res["session_complete"] = False
    return res


# ---------------------------------------------------------------- summary (offline)

def summary(out_root: Path = OUT_ROOT) -> dict:
    sessions = {}
    for d in DATES:
        try:
            sessions[d] = json.loads((out_root / f"quote_study_{d}" / "result.json").read_text("utf-8"))
        except (OSError, ValueError):
            sessions[d] = None
    rep = {"label": LABEL, "sessions_collected": sum(v is not None for v in sessions.values()), "feeds": {}}
    for feed in FEEDS:
        grid, per_time, pooled = {}, {}, []
        reasons = {}
        for hhmm in TIMES:
            row, vals = {}, []
            for d, s in sessions.items():
                c = (s or {}).get("cells", {}).get(f"{hhmm} {feed}")
                pit = (c or {}).get("pit") or {"usable": False, "reason": "NOT RUN"}
                if pit["usable"]:
                    row[d] = round(pit["cents"], 4)
                    vals.append(pit)
                else:
                    row[d] = pit["reason"]
                    reasons[pit["reason"]] = reasons.get(pit["reason"], 0) + 1
            grid[hhmm] = row
            n = len(vals)
            per_time[hhmm] = ({"n": n, "of": len(DATES), "median_cents": nearest_rank([v["cents"] for v in vals], 50),
                               "max_cents": max(v["cents"] for v in vals),
                               "median_bp": nearest_rank([v["bp"] for v in vals], 50),
                               "max_bp": max(v["bp"] for v in vals)}
                              if n >= 8 else {"n": n, "of": len(DATES), "result": f"INSUFFICIENT ({n} of {len(DATES)})"})
            pooled += vals
        pct = {"n": len(pooled)}
        for unit in ("cents", "bp"):
            xs = [v[unit] for v in pooled]
            for p in (50, 90, 95) + ((99,) if len(xs) >= 100 else ()):
                pct[f"p{p}_{unit}"] = nearest_rank(xs, p)
            pct[f"max_{unit}"] = max(xs) if xs else None
        rep["feeds"][feed] = {"grid_point_in_time_cents": grid, "unusable_counts": reasons,
                              "usable": len(pooled), "scheduled": len(DATES) * len(TIMES),
                              "per_time": per_time, "pooled_percentiles": pct}
    pairs = []
    for d, s in sessions.items():
        for hhmm in TIMES:
            a = ((s or {}).get("cells", {}).get(f"{hhmm} iex") or {}).get("pit") or {}
            b = ((s or {}).get("cells", {}).get(f"{hhmm} sip") or {}).get("pit") or {}
            if a.get("usable") and b.get("usable"):
                pairs.append((a, b))
    diffs = [a["cents"] - b["cents"] for a, b in pairs]
    rep["iex_vs_sip_as_returned_by_alpaca"] = {
        "complete_matched_pairs": len(pairs), "of": len(DATES) * len(TIMES),
        "median_diff_cents": nearest_rank(diffs, 50), "p90_diff_cents": nearest_rank(diffs, 90),
        "share_same_bid_and_ask": (sum(a["bid"] == b["bid"] and a["ask"] == b["ask"] for a, b in pairs) / len(pairs))
        if pairs else None}
    tw = {}
    for feed in FEEDS:
        for hhmm in TIMES:
            ws = [((s or {}).get("cells", {}).get(f"{hhmm} {feed}") or {}).get("tw") or {} for s in sessions.values()]
            ok = [w for w in ws if w.get("reported")]
            tw[f"{hhmm} {feed}"] = {"n": len(ok), "median_mean_bp": nearest_rank([w["mean_bp"] for w in ok], 50),
                                    "median_valid_share": nearest_rank([w["valid_share"] for w in ok], 50)}
    rep["time_weighted_separate"] = {"note": "50-second windows; the 2016-2021 pilot used 3-16 minute windows on "
                                             "SIP only, so the two are not directly comparable", "cells": tw}
    return rep


def main(argv=None, now=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["plan"]:
        print(json.dumps({"label": LABEL, "dates": DATES, "times_et": TIMES, "feeds": FEEDS,
                          "window_s": [-BEFORE_S, AFTER_S], "pages_per_cell": PAGES_PER_CELL,
                          "session_cap": SESSION_CAP, "study_cap": STUDY_CAP, "max_bytes": MAX_BYTES,
                          "max_age_s": MAX_AGE_S, "ready_after_et": "16:20", "cost_usd": 0,
                          "endpoint": "https://data.alpaca.markets/v2/stocks/quotes",
                          "requires": "feasibility/spread_measurement/QUOTE_STUDY_APPROVAL.json (decision Q3, owner only)"},
                         indent=1))
        return 0
    if argv[:1] == ["summary"]:
        print(json.dumps(summary(), indent=1, default=str))
        return 0
    if argv[:2] == ["collect", "--date"] and len(argv) == 3:
        d = argv[2]
        try:
            gate = gates(d, now or datetime.now(timezone.utc))
            remaining = min(SESSION_CAP, STUDY_CAP - used_so_far(OUT_ROOT))
            if remaining <= 0:
                raise Refused("the study's 700-request cap is used up")
        except Refused as e:
            print(f"REFUSED: {e}. No request sent.")
            return EXIT_REFUSED
        import requests
        from trading.alpaca_client import MissingCredentials, ReadOnlyAlpacaClient, load_credentials
        try:
            key, secret = load_credentials()
        except MissingCredentials as e:
            print(str(e))
            return EXIT_NO_KEYS
        http = CountingHttp(requests.Session(), cap=remaining, gap=MIN_GAP_S)
        res = collect(d, ReadOnlyAlpacaClient(key, secret, http=http), http, gate=gate)
        print(json.dumps({k: res[k] for k in ("date", "http_requests", "stop_reason", "log_stored", "result_stored",
                                              "session_complete")}, indent=1))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
