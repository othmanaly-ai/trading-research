"""Experiment 003 counts-only feasibility check (SPEC v1.0 section 9; owner approval O4, 2026-12-04). Offline, once.

Reads only: daily `session_date` + `close` (the two prior closes that classify each session), minute-file
`timestamp_utc` (bar coverage), SPY dividend `ex_date`, and the XNYS calendar. It never parses a price, volume or vwap
of a decision day, computes no return on or after a decision, outputs no per-date list or sequence, makes no request
and starts nothing else. Run: python -m trading.prior_day_feasibility
"""

import hashlib
import json
import math
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import NormalDist

import pandas as pd

from trading.experiment import PERIODS
from trading.sessions import sessions_between

ROOT = Path(__file__).resolve().parents[1]
EXP = Path("research/003_spy_prior_day_decline")
DAILY = Path("data/history/SPY/sip/all/daily.csv")
MANIFEST = Path("data/history/SPY/sip/all/manifest.json")
MINUTE_DIR = Path("data/history/SPY/sip/all/minute")
DIVIDENDS = Path("data/feasibility/execution_20261104T230142Z/corporate_actions.json")
LOG = Path("research/EXPLORATION_LOG.md")
LOG_ENTRY = ("SPY 2016-2021: prior-day decline counts at three thresholds from daily closes; minute-file timestamps "
             "for coverage; no prices on decision days, no outcome returns.")
THRESHOLDS = (-0.0100, -0.0075, -0.0150)          # primary first
BORDER = 0.0005                                   # 0.05 percentage points
SD, EDGE, RHO = 0.008, 0.00132, 0.2               # A5, fixed in SPEC section 6
Z = NormalDist().inv_cdf(0.95) + NormalDist().inv_cdf(0.80)
EXIT_REFUSED = 4


class Refused(Exception):
    pass


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def n_required(m: float | None) -> int:
    """SPEC section 6. m=None (no eligible signal): the unclustered floor."""
    de = 1.0 if m is None else 1 + (m - 1) * RHO
    return math.ceil(de * (Z * SD / EDGE) ** 2)


def _gates(root: Path) -> dict:
    lock = json.loads((root / EXP / "SPEC_LOCK.json").read_text("utf-8"))
    if sha(root / EXP / "SPEC.md") != lock["spec_sha256"]:
        raise Refused("SPEC.md does not match SPEC_LOCK.json")
    for rel, h in lock["data_sha256"].items():
        if sha(root / rel) != h:
            raise Refused(f"{rel} does not match its locked SHA-256")
    if LOG_ENTRY not in (root / LOG).read_text("utf-8"):
        raise Refused("exploration-log entry not written yet (SPEC section 9.4)")
    if list((root / "results" / "feasibility").glob("prior_day_decline_*")):
        raise Refused("the check already ran (one run approved)")
    return lock


def count(root: Path = ROOT, period: tuple[date, date] = PERIODS["development"]) -> dict:
    start, end = period
    sessions = sessions_between(start - timedelta(days=14), end)
    daily = pd.read_csv(root / DAILY, usecols=["session_date", "close"])       # the only two daily columns parsed
    close = {date.fromisoformat(s): float(c) for s, c in zip(daily["session_date"], daily["close"])}
    acts = json.loads((root / DIVIDENDS).read_text("utf-8"))["corporate_actions"]["cash_dividends"]
    ex = {date.fromisoformat(a["ex_date"]) for a in acts if a.get("symbol") == "SPY"}

    fails, signals, elig, border = Counter(), Counter(), Counter(), Counter()
    per_year = {t: Counter() for t in THRESHOLDS}
    elig_year = {t: Counter() for t in THRESHOLDS}
    months, ex_sig, early_sig = Counter(), 0, 0
    n_dev = n_prior = n_cov = 0
    for i, s in enumerate(sessions):
        if not start <= s.date <= end:
            continue
        n_dev += 1
        p1, p2 = (sessions[i - 1], sessions[i - 2]) if i >= 2 else (None, None)
        if p1 is None or p1.date not in close or p2.date not in close:
            fails["1 prior closes missing"] += 1
            continue
        n_prior += 1
        r = close[p1.date] / close[p2.date] - 1                                  # prior session only, never d
        cov = _coverage(root / MINUTE_DIR / f"{s.date}.csv", s)
        for c in cov:
            fails[c] += 1
        n_cov += not cov
        for t in THRESHOLDS:
            if abs(r - t) <= BORDER:
                border[t] += 1
            if r <= t:
                signals[t] += 1
                per_year[t][s.date.year] += 1
                if not cov:
                    elig[t] += 1
                    elig_year[t][s.date.year] += 1
                    if t == THRESHOLDS[0]:
                        months[(s.date.year, s.date.month)] += 1
        if r <= THRESHOLDS[0]:
            ex_sig += p1.date in ex
            early_sig += s.early_close or p1.early_close

    expected_q = [(y, m) for y in range(start.year, end.year + 1) for m in (3, 6, 9, 12)]
    missing_q = [f"{y}-{m:02d}" for y, m in expected_q if not any(e.year == y and e.month == m for e in ex)]
    t0 = THRESHOLDS[0]
    n_sig, n_el = signals[t0], elig[t0]
    m = n_el / len(months) if n_el else None
    need = n_required(m)
    top_year = max(elig_year[t0].values(), default=0)
    rules = {
        "A2": {"rule": "eligible -1.00% signals >= 100", "count": n_el, "decision": "pass" if n_el >= 100 else "abandon"},
        "A3": {"rule": "signals not eligible by coverage <= 10%", "not_eligible": n_sig - n_el, "signals": n_sig,
               "share": (n_sig - n_el) / n_sig if n_sig else None,
               "decision": "not applicable (0 signals)" if not n_sig else
               ("pass" if (n_sig - n_el) / n_sig <= 0.10 else "abandon")},
        "A4": {"rule": "largest single-year share of eligible -1.00% signals <= 60%", "largest_year_count": top_year,
               "share": top_year / n_el if n_el else None,
               "decision": "not applicable (0 eligible)" if not n_el else ("pass" if top_year / n_el <= 0.60 else "abandon")},
        "A5": {"rule": "eligible -1.00% signals >= n_required",
               "formula": "n_required = ceil(DE x ((z_0.95 + z_0.80) x sd / E)^2), DE = 1 + (m - 1) x rho",
               "inputs": {"z_0.95 + z_0.80": round(Z, 7), "sd": SD, "E": EDGE, "rho": RHO,
                          "m": m, "m_definition": "eligible -1.00% signals / months with >= 1 eligible -1.00% signal",
                          "months_with_signal": len(months), "DE": None if m is None else 1 + (m - 1) * RHO},
               "n_required": need, "count": n_el,
               "decision": "pass" if n_el >= need else "deferred: underpowered",
               "note": None if n_el else "zero eligible signals: m not calculated; shortfall against the unclustered floor"},
    }
    return {
        "sessions": {"development": n_dev, "with_both_prior_closes": n_prior, "eligible_by_coverage": n_cov,
                     "failed_condition": dict(sorted(fails.items()))},
        "signals": {f"{t:.4f}": {"total": signals[t], "per_year": dict(sorted(per_year[t].items())),
                                 "eligible": elig[t], "eligible_per_year": dict(sorted(elig_year[t].items())),
                                 "borderline_within_0.05pp": border[t]} for t in THRESHOLDS},
        "months_primary": {"months_with_eligible_signal": len(months), "largest_month": max(months.values(), default=0),
                           "mean_per_signal_month": m},
        "dividends": {"signals_after_stored_ex_date": ex_sig, "stored_ex_dates": len(ex),
                      "quarters_without_stored_ex_date": missing_q},
        "early_close_signals": early_sig,
        "rules": rules,
    }


def _coverage(path: Path, s) -> list[str]:
    """Failed coverage conditions 2-4 for session s, from bar start timestamps only."""
    if not path.exists():
        return ["2 no 09:59 bar", "3 no entry bar 10:01-10:03", "4 no exit bar C-1"]
    ts = pd.read_csv(path, usecols=["timestamp_utc"])["timestamp_utc"]         # no price or volume column is parsed
    starts = set(pd.to_datetime(ts, utc=True).tolist())
    o, c = pd.Timestamp(s.open_utc), pd.Timestamp(s.close_utc)
    m = lambda k: o + pd.Timedelta(minutes=k)
    out = []
    if m(29) not in starts:
        out.append("2 no 09:59 bar")
    if not any(m(k) in starts for k in (31, 32, 33)):
        out.append("3 no entry bar 10:01-10:03")
    if c - pd.Timedelta(minutes=1) not in starts:
        out.append("4 no exit bar C-1")
    return out


def _commit(root: Path) -> dict:
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "trading/prior_day_feasibility.py"], cwd=root,
                               capture_output=True, text=True).stdout.strip()
        return {"head": head, "check_code_uncommitted": bool(dirty)}
    except OSError:
        return {"head": None, "check_code_uncommitted": None}


def main(argv=None, root: Path = ROOT, period=PERIODS["development"]) -> int:
    try:
        lock = _gates(root)
    except (Refused, OSError, ValueError, KeyError) as e:
        print(f"REFUSED: {e}. Nothing counted.")
        return EXIT_REFUSED
    result = count(root, period)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = root / "results" / "feasibility" / f"prior_day_decline_{stamp}"
    out.mkdir(parents=True)
    result["provenance"] = {
        "label": "COUNTS ONLY (experiment 003 SPEC v1.0 section 9). No decision-day price, no return, no per-date list.",
        "spec_sha256": lock["spec_sha256"], "period": [str(period[0]), str(period[1])],
        "files_sha256": {str(p): sha(root / p) for p in (DAILY, MANIFEST, DIVIDENDS)},
        "columns_parsed": {"daily.csv": ["session_date", "close"], "minute/<date>.csv": ["timestamp_utc"],
                           "corporate_actions.json": ["symbol", "ex_date"]},
        "code": _commit(root), "run_utc": stamp,
    }
    (out / "counts.json").write_text(json.dumps(result, indent=1) + "\n", "utf-8")
    print(json.dumps(result, indent=1))
    print(f"saved_to: {out.relative_to(root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
