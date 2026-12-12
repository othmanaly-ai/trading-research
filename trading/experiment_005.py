"""Experiment 005: ETF pullback swing, $10 per trade (research/005_etf_pullback_swing/SPEC.md, locked by SPEC_LOCK.json).

A0 (owner O3, 2026-12-12): counts signals, the one-position rule and entry fills, no outcome.
Replay (owner O4, 2026-12-12): the one development scoring run, rules A1-A6. Adjusted prices (owner D_PRICES.json).
Stored SIP bars, development period 2016-01-04 to 2021-12-31 only. No broker, no orders.

  python -m trading.experiment_005 a0       the one counts-only run
  python -m trading.experiment_005 replay   the one development scoring run
Both refuse if they already ran or the lock differs.

Replay interpretations, fixed before the run (none looks at an outcome):
  - The stop is active from the fill bar itself (a fill bar whose low reaches S stops out at once: pessimistic).
  - Gap: a session after the entry session whose official daily open is below S exits at that open x (1 - c).
  - Exit decision bar: 15:54 on a normal day; on an early close, the last regular minute (spec 3.1). Stops are
    checked on every bar from the fill through the decision bar.
  - "Average of the five previous daily closes" = the five sessions before the current one.
  - A missing decision bar or minute file before the trade has exited makes it UNRESOLVED (spec 3.6): 0 bp for A1,
    and exit at its worst observed low x (1 - c) for A2/A3. An unresolved trade blocks new signals through its 5th
    session, the latest it could have exited.
  - A4 years and A5 means use each trade's entry date. A4 fails if aggregate net is not positive.
  - The A5 benchmark tries SPY on every session from the 6th of the period on (so the 5-day average exists).

Two things the locked text leaves open, handled without looking at any outcome:
  - Data: section 3.1 names data/history/<SYM>/sip/all/ (Alpaca adjustment `all`), while section 2 says prices are raw.
    Only `all` is on disk, so A0 uses the data 3.1 names and records the contradiction; it must be settled before O4.
  - One position at a time needs each trade's exit day, and A0 may compute no exit. So A0 reports bounds:
      minimum = every trade holds the full 5 sessions (blocks signals on its entry session through the 4th session after)
      maximum = every trade exits on its entry session (blocks nothing after it)
    The true count lies between them. A0 passes only if the minimum reaches 60, fails if the maximum is below 60, and is
    UNDETERMINED otherwise (then exit days are needed, which is an owner decision, not something A0 does).
"""

from __future__ import annotations

import csv
import functools
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "research" / "005_etf_pullback_swing"
HIST = ROOT / "data" / "history"
OUT = ROOT / "results" / "experiment_005"
SYMBOLS = ("SPY", "QQQ", "IWM", "DIA")                      # 3.2, also the tie order
DEV = ("2016-01-04", "2021-12-31")
MIN_FILLS, HOLD = 60, 5
CASES = {"documented": 0.0001, "conservative": 0.0003}      # 2: c per side


class LockError(RuntimeError):
    pass


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check_lock(exp: Path = EXP, root: Path = ROOT) -> dict:
    lock = json.loads((exp / "SPEC_LOCK.json").read_text(encoding="utf-8"))
    if _sha(exp / "SPEC.md") != lock["spec_sha256"]:
        raise LockError("SPEC.md differs from the locked text; record a new version instead of running")
    for rel, h in lock["data_sha256"].items():
        if _sha(root / rel) != h:
            raise LockError(f"{rel} differs from the locked data")
    return lock


def load_daily(sym: str, hist: Path = HIST) -> list[tuple[str, float, float]]:
    """(session_date, open, close)."""
    with (hist / sym / "sip" / "all" / "daily.csv").open(newline="", encoding="utf-8") as f:
        return [(r["session_date"], float(r["open"]), float(r["close"])) for r in csv.DictReader(f)]


def load_closes(sym: str, hist: Path = HIST) -> list[tuple[str, float]]:
    with (hist / sym / "sip" / "all" / "daily.csv").open(newline="", encoding="utf-8") as f:
        return [(r["session_date"], float(r["close"])) for r in csv.DictReader(f)]


def load_minutes(sym: str, day: str, hist: Path = HIST) -> dict[str, tuple[float, float]]:
    """ET 'HH:MM' -> (low, close) for one session; empty when the file is missing."""
    p = hist / sym / "sip" / "all" / "minute" / f"{day}.csv"
    if not p.is_file():
        return {}
    with p.open(newline="", encoding="utf-8") as f:
        return {r["timestamp_et"][11:16]: (float(r["low"]), float(r["close"])) for r in csv.DictReader(f)}


def signals(closes: dict[str, list[tuple[str, float]]], dev: tuple[str, str] = DEV) -> list[dict]:
    """3.3: per session t, the chosen ETF (largest 3-session decline, ties by SYMBOLS order) among those signalling."""
    days = sorted({d for s in closes.values() for d, _ in s if dev[0] <= d <= dev[1]})
    idx = {s: {d: i for i, (d, _) in enumerate(v)} for s, v in closes.items()}
    out = []
    for t in days:
        cands = []
        for k, s in enumerate(SYMBOLS):
            if s not in closes or t not in idx[s]:
                continue
            i, c = idx[s][t], [x for _, x in closes[s]]
            if i < 199:                                      # needs 200 sessions t-199..t
                continue
            if not (c[i] < c[i - 1] < c[i - 2] < c[i - 3]):
                continue
            if not c[i] > sum(c[i - 199:i + 1]) / 200:
                continue
            cands.append((c[i] / c[i - 3] - 1, k, s))
        if cands:
            dec, _, s = min(cands)                           # most negative decline first, then the fixed order
            out.append({"t": t, "symbol": s, "decline": dec, "candidates": [x[2] for x in sorted(cands)]})
    return out


def _cent_up(x: float) -> float:
    return math.ceil(round(x * 100, 9)) / 100


def entry(minutes: dict[str, tuple[float, float]], c: float) -> dict:
    """3.4: limit = 09:59 close x (1 + c), rounded up to a cent; filled if any 10:00-10:09 low <= limit."""
    if "09:59" not in minutes:
        return {"filled": False, "reason": "no 09:59 bar"}
    lim = _cent_up(minutes["09:59"][1] * (1 + c))
    window = [f"10:0{m}" for m in range(10)]
    if not any(w in minutes for w in window):
        return {"filled": False, "reason": "no 10:00-10:09 bar", "limit": lim}
    hit = next((w for w in window if w in minutes and minutes[w][0] <= lim), None)
    return {"filled": hit is not None, "limit": lim, "fill_minute": hit, "reason": None if hit else "limit not reached"}


def count(closes: dict[str, list[tuple[str, float]]], minutes_of, c: float) -> dict:
    """Fills under both blocking bounds. minutes_of(symbol, day) -> minute map. No exit is computed."""
    sessions = sorted({d for s in closes.values() for d, _ in s})
    nxt = {d: sessions[i + 1] for i, d in enumerate(sessions[:-1])}
    pos = {d: i for i, d in enumerate(sessions)}
    res = {}
    for bound, block in (("minimum", HOLD - 1), ("maximum", 0)):
        free_from, fills, misses, log = -1, 0, {}, []
        for s in signals(closes):
            if pos[s["t"]] < free_from:
                continue                                     # a position is open at this close: ignored, not queued
            day = nxt.get(s["t"])
            if day is None or day > DEV[1]:
                misses["entry day outside development"] = misses.get("entry day outside development", 0) + 1
                continue
            e = entry(minutes_of(s["symbol"], day), c)
            if e["filled"]:
                fills += 1
                free_from = pos[day] + block                 # signals from this session on may enter again
                log.append({"signal": s["t"], "entry_day": day, "symbol": s["symbol"]})
            else:
                misses[e["reason"]] = misses.get(e["reason"], 0) + 1
        res[bound] = {"fills": fills, "not_filled": misses, "fills_by_symbol": {k: sum(1 for x in log if x["symbol"] == k) for k in SYMBOLS},
                      "fills_by_year": {y: sum(1 for x in log if x["entry_day"][:4] == y) for y in sorted({x["entry_day"][:4] for x in log})}}
    lo, hi = res["minimum"]["fills"], res["maximum"]["fills"]
    res["a0"] = "PASS" if lo >= MIN_FILLS else "FAIL (BELOW MINIMUM SAMPLE)" if hi < MIN_FILLS else "UNDETERMINED"
    return res


# ---------------------------------------------------------------- replay (O4)

FEES = {"documented": 0.02, "conservative": 0.04}            # 2: whole round trip, each fee rounded separately
STOP = 0.96


def _cent_down(x: float) -> float:
    return math.floor(round(x * 100, 9)) / 100


@functools.lru_cache(maxsize=None)
def decision_minute(day: str) -> str:
    """15:54 on a normal session; the last regular minute on an early close."""
    import exchange_calendars as xc
    from zoneinfo import ZoneInfo
    close = xc.get_calendar("XNYS").schedule.loc[day, "close"].tz_convert(ZoneInfo("America/New_York"))
    if (close.hour, close.minute) == (16, 0):
        return "15:54"
    m = close.hour * 60 + close.minute - 1
    return f"{m // 60:02d}:{m % 60:02d}"


def trade(sym: str, sessions: list[tuple[str, float, float]], k: int, minutes_of, c: float, fee: float,
          dec_of=decision_minute) -> dict | None:
    """One trade entered on sessions[k] (3.4-3.6). None when the entry does not fill."""
    day = sessions[k][0]
    m = minutes_of(sym, day)
    e = entry(m, c)
    if not e["filled"]:
        return None
    L = e["limit"]; S = _cent_down(L * STOP); q = math.floor((10.0 - fee) / L * 1e9) / 1e9
    worst, i = L, 0
    for i in range(HOLD):
        j = k + i
        if j >= len(sessions):
            break
        d, op, _ = sessions[j]
        if i > 0:
            if op < S:
                return _close(sym, day, sessions[j][0], L, q, S, op, "gap", c, fee, i)
            m = minutes_of(sym, d)
        if not m:
            break
        dec = dec_of(d)
        start = e["fill_minute"] if i == 0 else "00:00"
        for t in sorted(m):
            if t < start or t > dec:
                continue
            worst = min(worst, m[t][0])
            if m[t][0] <= S:
                return _close(sym, day, d, L, q, S, S, "stop", c, fee, i)
        if dec not in m:
            break
        prev5 = [x[2] for x in sessions[max(0, j - 5):j]]
        px = m[dec][1]
        if len(prev5) == 5 and px > sum(prev5) / 5:
            return _close(sym, day, d, L, q, S, px, "early", c, fee, i)
        if i == HOLD - 1:
            return _close(sym, day, d, L, q, S, px, "time", c, fee, i)
    # unresolved: no exit price invented
    net = q * (worst * (1 - c) - L) - fee
    return {"symbol": sym, "entry_day": day, "exit_day": None, "reason": "unresolved", "limit": L, "stop": S,
            "qty": q, "move_bp": 0.0, "net": net, "blocks_through": k + HOLD - 1, "session_index": i}


def _close(sym, day, xday, L, q, S, px, reason, c, fee, i) -> dict:
    return {"symbol": sym, "entry_day": day, "exit_day": xday, "reason": reason, "limit": L, "stop": S, "qty": q,
            "exit_px": px * (1 - c), "move_bp": abs(px / L - 1) * 1e4, "net": q * (px * (1 - c) - L) - fee,
            "session_index": i}


def replay_case(daily: dict[str, list[tuple[str, float, float]]], minutes_of, c: float, fee: float,
                dev: tuple[str, str] = DEV, dec_of=decision_minute) -> dict:
    closes = {s: [(d, cl) for d, _, cl in v] for s, v in daily.items()}
    pos = {s: {d: i for i, (d, _, _) in enumerate(v)} for s, v in daily.items()}
    trades, busy_until = [], ""
    for sg in signals(closes, dev):
        if sg["t"] <= busy_until:
            continue                                         # open (or unresolved) at this close: ignored
        s = sg["symbol"]; k = pos[s][sg["t"]] + 1
        if k >= len(daily[s]) or daily[s][k][0] > dev[1]:
            continue
        tr = trade(s, daily[s], k, minutes_of, c, fee, dec_of)
        if tr is None:
            continue
        trades.append(tr | {"signal": sg["t"]})
        if tr["exit_day"]:   # flat at the exit session's close: signals from that session on may enter
            busy_until = daily[s][pos[s][tr["exit_day"]] - 1][0]
        else:                # unresolved: blocked through its 5th session
            busy_until = daily[s][min(tr["blocks_through"], len(daily[s]) - 1)][0]
    return {"trades": trades}


def benchmark(spy: list[tuple[str, float, float]], minutes_of, c: float, fee: float, dev: tuple[str, str] = DEV,
              dec_of=decision_minute) -> list[dict]:
    out, k = [], 5
    while k < len(spy) and spy[k][0] <= dev[1]:
        tr = trade("SPY", spy, k, minutes_of, c, fee, dec_of)
        if tr is None:
            k += 1
            continue
        out.append(tr)
        if tr["exit_day"]:
            k = next(i for i, x in enumerate(spy) if x[0] == tr["exit_day"]) + 1
        else:
            k = tr["blocks_through"] + 1
    return out


def rules(doc: list[dict], cons: list[dict], bench: list[dict]) -> dict:
    import statistics
    n = len(doc); net = sum(t["net"] for t in doc); best3 = sum(sorted((t["net"] for t in doc), reverse=True)[:3])
    years = {}
    for t in doc:
        years[t["entry_day"][:4]] = years.get(t["entry_day"][:4], 0.0) + t["net"]
    unres = sum(1 for t in doc if t["reason"] == "unresolved")
    bmean = sum(t["net"] for t in bench) / len(bench) if bench else 0.0
    v = {"A1": statistics.median(t["move_bp"] for t in doc) if doc else 0.0, "A2_net": net,
         "A2_mean": net / n if n else 0.0, "A3_net": sum(t["net"] for t in cons),
         "A4_best3_share": best3 / net if net > 0 else None, "A4_years_positive": sum(1 for y in years.values() if y > 0),
         "A4_years": years, "A5_mean": net / n if n else 0.0, "A5_benchmark_mean": bmean, "A6_unresolved": unres,
         "A6_share": unres / n if n else 1.0}
    ok = {"A1": v["A1"] >= 66, "A2": net > 0 and v["A2_mean"] > 0, "A3": v["A3_net"] >= 0,
          "A4": net > 0 and v["A4_best3_share"] < 0.5 and v["A4_years_positive"] >= 4,
          "A5": v["A5_mean"] > bmean, "A6": v["A6_share"] <= 0.05}
    failed = [k for k, x in ok.items() if not x]
    return {"values": v, "pass": ok, "verdict": "DEVELOPMENT PASS (reused data)" if not failed else f"FAILED_DEVELOPMENT at {', '.join(failed)}"}


def replay() -> dict:
    out = OUT / "replay.json"
    if out.exists():
        raise RuntimeError(f"the development replay already ran ({out}); O4 allows one")
    if not (EXP / "O4_APPROVAL.json").is_file():
        raise RuntimeError("O4 is not recorded")
    a0rec = json.loads((OUT / "a0_counts.json").read_text(encoding="utf-8"))
    if a0rec["a0"] != "PASS":
        raise RuntimeError("A0 did not pass")
    lock = check_lock()
    daily = {s: load_daily(s) for s in SYMBOLS}
    cases = {k: replay_case(daily, load_minutes, CASES[k], FEES[k])["trades"] for k in CASES}
    bench = benchmark(daily["SPY"], load_minutes, CASES["documented"], FEES["documented"])
    r = rules(cases["documented"], cases["conservative"], bench)
    rec = {"experiment": "005_etf_pullback_swing", "kind": "development replay (one run, O4)",
           "spec_sha256": lock["spec_sha256"], "computed_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "data": "adjusted SIP (`all`), owner decision D_PRICES.json: ex-dividend drops removed, slightly favours the rule",
           "period": list(DEV), "fills": {k: len(v) for k, v in cases.items()}, "benchmark_trades": len(bench),
           "exit_reasons": {k: {r_: sum(1 for t in v if t["reason"] == r_) for r_ in ("early", "time", "stop", "gap", "unresolved")} for k, v in cases.items()},
           "rules": r, "trades": cases, "benchmark": bench}
    OUT.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return rec


def a0() -> dict:
    out = OUT / "a0_counts.json"
    if out.exists():
        raise RuntimeError(f"A0 already ran ({out}); O3 allows one run")
    lock = check_lock()
    closes = {s: load_closes(s) for s in SYMBOLS}
    sig = signals(closes)
    cases = {k: count(closes, load_minutes, c) for k, c in CASES.items()}
    rec = {"experiment": "005_etf_pullback_swing", "kind": "A0 counts only (no exit, stop or result computed)",
           "spec_sha256": lock["spec_sha256"], "computed_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "data": "data/history/<SYM>/sip/all (Alpaca adjustment `all`, as spec 3.1 names); spec section 2 says raw: contradiction, settle before O4",
           "period": list(DEV), "signal_days": len(sig), "signals_by_symbol": {s: sum(1 for x in sig if x["symbol"] == s) for s in SYMBOLS},
           "min_fills": MIN_FILLS, "cases": cases, "verdict_decided_by": "documented",
           "a0": cases["documented"]["a0"]}
    OUT.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return rec


if __name__ == "__main__":
    if sys.argv[1:] == ["replay"]:
        r = replay()
        print(json.dumps({k: r[k] for k in ("fills", "benchmark_trades", "exit_reasons")} | {"verdict": r["rules"]["verdict"],
                          "pass": r["rules"]["pass"], "values": r["rules"]["values"]}, indent=1))
        sys.exit(0)
    if sys.argv[1:] != ["a0"]:
        print(__doc__); sys.exit(2)
    r = a0()
    d = r["cases"]["documented"]
    print(json.dumps({"a0": r["a0"], "signal_days": r["signal_days"], "fills_min": d["minimum"]["fills"],
                      "fills_max": d["maximum"]["fills"], "conservative": {k: r["cases"]["conservative"][k]["fills"] for k in ("minimum", "maximum")}}, indent=1))
