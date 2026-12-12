"""Experiment 009 forward shadow record: hold $10 of BTC/USD only in weeks after an up week (research/009_crypto_trend/SPEC.md).

Implements the locked spec (D1, D2 = forward shadow record, O1; see SPEC_LOCK.json). Display and research only:
no broker, no keys, no orders. Reads Alpaca's public crypto hourly bars (no credentials are sent) from the week
before the first shadow Monday onward. It never requests dates on or before the reserved-period end (2026-10-30).

  python -m trading.experiment_009 record     append every newly completed week to shadow_weeks.csv (amend-only)
  python -m trading.experiment_009 show       print the stored record without fetching anything

Interpretations of the spec text, fixed here before any week is recorded:
  - daily bar = the UTC calendar day built from hourly bars (open of its first bar, close of its last); a day with no
    hourly bar is missing.
  - w = close(M-1) / close(M-8) - 1: the return over the last 7 completed daily bars, close to close.
  - a week M is complete once the hourly bar opening at M+7d exists, because its exit or mark needs that open.
  - weekly net = value at the end of the week minus value at its start ($10 spent on the entry week; the previous mark
    otherwise). A week out counts $0. Exit costs fall in the week whose end triggers the exit.
O2 (the A0 power check) and O3 (scoring) are NOT approved: this module only records weeks; it computes no verdict.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "research" / "009_crypto_trend"
SPEC, LOCK, RECORD = EXP / "SPEC.md", EXP / "SPEC_LOCK.json", EXP / "shadow_weeks.csv"
OUT = ROOT / "results" / "experiment_009"
BARS_URL = "https://data.alpaca.markets/v1beta3/crypto/us/bars"
SYMBOL = "BTC/USD"
FIRST_MONDAY = datetime(2026, 12, 14, tzinfo=timezone.utc)   # first Monday after the 2026-12-12 lock
RESERVED_END = datetime(2026, 10, 31, tzinfo=timezone.utc)    # never request anything before this
BUDGET, STOP = 10.0, 0.15
FEE = 0.0025                                                    # 2: taker fee per side
CASES = {"documented": 0.0005, "conservative": 0.0015}          # 2: spread + slippage per side
FIELDS = ["week_start_utc", "w_7d", "missing_days", "decision", "action", "entry_price", "exit_price", "exit_reason",
          "net_documented", "net_conservative", "bh_net_documented", "bh_net_conservative", "hourly_bars", "spec_sha256",
          "recorded_utc"]


class LockError(RuntimeError):
    pass


def check_lock() -> str:
    sha = hashlib.sha256(SPEC.read_bytes()).hexdigest()
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    if sha != lock["spec_sha256"]:
        raise LockError(f"SPEC.md changed since the lock ({sha[:12]} != {lock['spec_sha256'][:12]}); record a new version, never edit the lock")
    return sha


def fetch_hourly(start: datetime, end: datetime) -> list[dict]:
    if start < RESERVED_END:
        raise ValueError("refusing to request dates on or before the reserved-period end (2026-10-30)")
    bars, token = [], None
    while True:
        q = {"symbols": SYMBOL, "timeframe": "1Hour", "limit": "10000",
             "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}
        if token:
            q["page_token"] = token
        with urllib.request.urlopen(f"{BARS_URL}?{urllib.parse.urlencode(q)}", timeout=20) as r:
            d = json.load(r)
        bars += d.get("bars", {}).get(SYMBOL, [])
        token = d.get("next_page_token")
        if not token:
            return bars


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def daily(hourly: list[dict]) -> dict[date, dict]:
    days: dict[date, dict] = {}
    for b in sorted(hourly, key=lambda b: b["t"]):
        k = _ts(b["t"]).date()
        if k not in days:
            days[k] = {"o": b["o"], "c": b["c"]}
        days[k]["c"] = b["c"]
    return days


def weeks(hourly: list[dict], first_monday: datetime = FIRST_MONDAY) -> list[dict]:
    """Every complete week from first_monday, in order, as the spec's rule plays them out. Pure: bars in, rows out."""
    hb = sorted(({**b, "dt": _ts(b["t"])} for b in hourly), key=lambda b: b["dt"])
    days = daily(hourly)
    first_at = lambda t: next((b for b in hb if b["dt"] >= t), None)

    def signal(m: datetime) -> tuple[float | None, int, str]:
        d7 = [(m - timedelta(days=k)).date() for k in range(1, 8)]
        missing = sum(1 for d in d7 if d not in days)
        prev = (m - timedelta(days=8)).date()
        if missing >= 2 or d7[0] not in days or prev not in days:   # 3: two or more missing days -> out
            return None, missing, "out (missing data)"
        w = days[d7[0]]["c"] / days[prev]["c"] - 1
        return w, missing, "in" if w > 0 else "out"

    st = {k: {"qty": 0.0, "mark": 0.0, "entry": None} for k in CASES}
    bh = {k: None for k in CASES}
    rows, m = [], first_monday
    while True:
        nxt = m + timedelta(days=7)
        open_now, open_next = first_at(m), first_at(nxt)
        if open_now is None or open_next is None:
            return rows                                            # week not complete yet: no price after M+7d
        w, missing, decision = signal(m)
        w_next, _, decision_next = signal(nxt)
        week_bars = [b for b in hb if m <= b["dt"] < nxt]
        row = {"week_start_utc": m.strftime("%Y-%m-%d"), "w_7d": "" if w is None else f"{w:.6f}", "missing_days": missing,
               "decision": decision, "hourly_bars": len(week_bars), "entry_price": "", "exit_price": "", "exit_reason": ""}
        actions = set()
        for k, c in CASES.items():
            s = st[k]
            start_value = s["mark"] if s["qty"] else 0.0
            if decision == "in" and not s["qty"]:                  # 3: entry at the Monday open plus slippage, fee in BTC
                px = open_now["o"] * (1 + c)
                s["qty"], s["entry"], start_value = BUDGET / px * (1 - FEE), px, BUDGET
                actions.add("enter"); row["entry_price"] = f"{open_now['o']:.2f}"
            elif decision != "in" and s["qty"]:                     # defensive: an exit is always booked at the prior week's end
                raise AssertionError("position held into an out week")
            end_value = 0.0
            if s["qty"]:
                stop = s["entry"] * (1 - STOP)
                hit = next((b for b in week_bars if b["l"] <= stop), None)
                if hit:                                             # 3: stop at the stop, or the open if it gapped below
                    px = min(stop, hit["o"]) * (1 - c)
                    end_value = s["qty"] * px * (1 - FEE); s["qty"] = 0.0
                    actions.add("stopped"); row["exit_price"] = f"{min(stop, hit['o']):.2f}"; row["exit_reason"] = "stop"
                elif decision_next != "in":                         # 3: sell at the open of the first Monday that is out
                    px = open_next["o"] * (1 - c)
                    end_value = s["qty"] * px * (1 - FEE); s["qty"] = 0.0
                    actions.add("exit"); row["exit_price"] = f"{open_next['o']:.2f}"; row["exit_reason"] = "signal out"
                else:
                    end_value = s["mark"] = s["qty"] * open_next["o"]
                    actions.add("hold")
            row[f"net_{k}"] = f"{end_value - start_value:.4f}" if (start_value or end_value) else "0.0000"
            if bh[k] is None:                                       # 4: buy and hold from the first Monday, same costs
                bh[k] = {"qty": BUDGET / (open_now["o"] * (1 + c)) * (1 - FEE), "mark": BUDGET}
            new_mark = bh[k]["qty"] * open_next["o"]
            row[f"bh_net_{k}"] = f"{new_mark - bh[k]['mark']:.4f}"; bh[k]["mark"] = new_mark
        row["action"] = "+".join(sorted(actions)) or "none"
        rows.append(row)
        m = nxt


def record(now: datetime | None = None, hourly: list[dict] | None = None) -> dict:
    sha = check_lock()
    now = now or datetime.now(timezone.utc)
    if hourly is None:
        hourly = fetch_hourly(FIRST_MONDAY - timedelta(days=8), now)
        snap = OUT / now.strftime("%Y%m%dT%H%M%SZ")
        snap.mkdir(parents=True, exist_ok=True)
        (snap / "hourly_bars.json").write_text(json.dumps({"symbol": SYMBOL, "source": BARS_URL, "retrieved_utc": now.isoformat(),
                                                           "bars": hourly}), encoding="utf-8")
    rows = weeks(hourly)
    stored = list(csv.DictReader(RECORD.open(encoding="utf-8"))) if RECORD.exists() else []
    keys = [f for f in FIELDS if f not in ("spec_sha256", "recorded_utc")]
    revised = [r["week_start_utc"] for r, n in zip(stored, rows) if any(str(r[k]) != str(n[k]) for k in keys)]
    new = rows[len(stored):]
    if new:
        exists = RECORD.exists()
        with RECORD.open("a", encoding="utf-8", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=FIELDS)
            if not exists:
                wr.writeheader()
            for r in new:
                wr.writerow({**r, "spec_sha256": sha, "recorded_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ")})
    return {"appended": [r["week_start_utc"] for r in new], "stored_before": len(stored), "revised_upstream": revised,
            "next_complete_after": (FIRST_MONDAY + timedelta(days=7 * (len(rows) + 1))).strftime("%Y-%m-%d 01:00 UTC")}


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "show"
    if cmd == "record":
        res = record()
        print(f"appended {len(res['appended'])} week(s): {', '.join(res['appended']) or 'none'}")
        if res["revised_upstream"]:
            print(f"NOTE: re-fetched bars now give different values for stored weeks {res['revised_upstream']}; the stored rows were kept unchanged")
        print(f"next week completes after {res['next_complete_after']}. Record: {RECORD.relative_to(ROOT)}. No orders; no verdict (O2/O3 not approved).")
        return 0
    if cmd == "show":
        check_lock()
        if not RECORD.exists():
            print("no weeks recorded yet; the first week (from 2026-12-14) completes after 2026-12-21 01:00 UTC")
            return 0
        for r in csv.DictReader(RECORD.open(encoding="utf-8")):
            print(f"{r['week_start_utc']}  {r['decision']:<18} {r['action']:<14} net {r['net_documented']:>8} (cons {r['net_conservative']:>8})  hold {r['bh_net_documented']:>8}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
