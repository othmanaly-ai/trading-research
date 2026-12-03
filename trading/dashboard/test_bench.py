"""Strategy Test Bench (Research desk, read-only): does an apparent edge survive execution costs, and does it
depend on a few unusually good days?

Reads stored records only: research-run trade journals (results/research/<mode>/<run>/<strategy>_journal.csv),
the stored summaries of the closed experiments (results/experiment_00*/), and one labelled SYNTHETIC example.
It runs no strategy, re-opens no experiment, fetches nothing, imports no broker code and never reads Stage A
or other candidate data. HISTORICAL journals are accepted only when every session is in the development period.

Cost scenarios reuse trading.costs.CostModel and the backtest's own close-out formula
(trading.backtest._net_if_closed). Recorded fills already include the recorded cost model, so a scenario is
repriced from the PRE-COST reference prices; if those are missing but the recorded costs and cost model are
known, only the incremental difference is applied (approximate); otherwise the scenario is UNAVAILABLE.
A positive result here is development evidence only; it never promotes or approves a strategy.
"""

import csv
import json
import math
from datetime import date
from pathlib import Path

from trading import costs as C
from trading.backtest import _net_if_closed
from trading.history import period_of

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RESEARCH_ROOT = PROJECT_ROOT / "results" / "research"
EXPERIMENT_ROOTS = {"001": PROJECT_ROOT / "results" / "experiment_001", "002": PROJECT_ROOT / "results" / "experiment_002"}
THIN_SAMPLE = 30                 # fewer trades than this is flagged as a thin sample
MAX_BP = 500.0                   # largest accepted custom cost input, per field
TIERS = {m.name: m for m in (C.BASE, C.STRESS, C.SEVERE)}
LABEL = ("STRATEGY TEST BENCH: stored records and modeled costs only. Development evidence at most; never a "
         "backtest of the holdout, never broker results, and never an approval or promotion of a strategy.")

# A small, fully synthetic run (hand-checkable). Recorded at the BASE tier. Not market data.
SYNTHETIC = {
    "strategy": "synthetic-example", "instrument": "SYN", "start_equity": 10_000.0, "cost_model": "base",
    "trades": [  # (date, direction, shares, entry reference, exit reference, exit reason)
        ("2030-01-02", 1, 100, 50.00, 50.40, "time exit"),
        ("2030-01-03", 1, 100, 50.40, 50.20, "stop"),
        ("2030-01-06", -1, 100, 50.20, 50.05, "time exit"),
        ("2030-01-07", 1, 100, 50.05, 50.07, "time exit"),
        ("2030-01-08", 1, 100, 50.07, 49.90, "stop"),
        ("2030-01-09", 1, 100, 49.90, 50.60, "time exit"),
    ],
}


class BenchError(ValueError):
    pass


def _rel(p: Path) -> str:
    try:
        return p.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return p.as_posix()


# ---------------------------------------------------------------- reading stored records

def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _journal_runs(root: Path) -> list[dict]:
    runs = []
    for j in sorted(root.glob("*/*/*_journal.csv")):
        prov_p = j.with_name(j.name.replace(".csv", ".provenance.json"))
        try:
            prov = json.loads(prov_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prov = {}
        sid = j.name[: -len("_journal.csv")]
        runs.append({"id": f"journal:{j.parent.parent.name}/{j.parent.name}/{sid}", "path": j, "prov": prov,
                     "strategy": sid, "mode": prov.get("mode") or j.parent.parent.name.upper()})
    return runs


def _synthetic_trades() -> list[dict]:
    rec = TIERS[SYNTHETIC["cost_model"]]
    out = []
    for d, side, q, pe, px, why in SYNTHETIC["trades"]:
        net = _net_if_closed(rec, side, q, pe, px)
        gross = side * q * (px - pe)
        out.append({"date": d, "direction": side, "shares": q, "entry_ref": pe, "exit_ref": px, "exit_reason": why,
                    "recorded_gross": gross, "recorded_costs": gross - net, "recorded_net": net, "missing": []})
    return out


def _journal_trades(path: Path) -> tuple[list[dict], int, list[str]]:
    trades, sessions, dates = [], 0, []
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            sessions += 1
            dates.append(r.get("session_date") or "")
            if (r.get("decision") or "") != "enter":
                continue
            t = {"date": r.get("session_date"), "direction": _num(r.get("signal_direction")), "shares": _num(r.get("shares")),
                 "entry_ref": _num(r.get("entry_reference")), "exit_ref": _num(r.get("exit_reference")),
                 "exit_reason": r.get("exit_reason") or None, "recorded_gross": _num(r.get("gross_pnl")),
                 "recorded_costs": _num(r.get("modeled_costs")), "recorded_net": _num(r.get("net_pnl"))}
            t["direction"] = int(t["direction"]) if t["direction"] in (1.0, -1.0) else None
            t["missing"] = [k for k in ("direction", "shares", "entry_ref", "exit_ref", "recorded_net") if t[k] is None]
            trades.append(t)
    return trades, sessions, dates


def _experiment_summary(eid: str) -> dict | None:
    root = EXPERIMENT_ROOTS[eid]
    files = sorted(p for p in root.glob("*.json") if "." not in p.stem.split("Z", 1)[-1]) if root.is_dir() else []
    if not files:
        return None
    d = json.loads(files[-1].read_text(encoding="utf-8"))
    if d.get("period") != "development":
        return None                                   # only development-period summaries are shown
    tiers = d.get("results_by_cost") or d.get("primary") or {}
    return {"file": files[-1], "data": d, "tiers": tiers}


def list_runs() -> list[dict]:
    """Every selectable run with what it can show. Nothing is computed here beyond counting rows."""
    out = [{"id": "synthetic", "label": "Synthetic example (SYNTHETIC, not market data)", "kind": "trade_level",
            "mode": "SYNTHETIC", "strategy": SYNTHETIC["strategy"], "dates": [SYNTHETIC["trades"][0][0], SYNTHETIC["trades"][-1][0]],
            "feed": "none (synthetic)", "trades": len(SYNTHETIC["trades"]), "source": "trading/dashboard/test_bench.py (SYNTHETIC)",
            "recorded_cost_model": SYNTHETIC["cost_model"]}]
    for r in _journal_runs(RESEARCH_ROOT):
        trades, sessions, dates = _journal_trades(r["path"])
        days = sorted(x for x in dates if x)
        dev = r["mode"] != "HISTORICAL_REPLAY" or (days and all(period_of(date.fromisoformat(x)) == "development" for x in days))
        out.append({"id": r["id"], "label": f"{r['strategy']} · {r['mode']} run {r['path'].parent.name}",
                    "kind": "trade_level" if dev else "refused", "mode": r["mode"], "strategy": r["strategy"],
                    "dates": [days[0], days[-1]] if days else [None, None], "feed": r["prov"].get("feed"),
                    "trades": len(trades), "sessions": sessions, "source": _rel(r["path"]),
                    "recorded_cost_model": r["prov"].get("cost_model"),
                    "refused_reason": None if dev else "contains sessions outside the development period"})
    for eid in EXPERIMENT_ROOTS:
        s = _experiment_summary(eid)
        if not s:
            continue
        base = s["tiers"].get("base", {})
        out.append({"id": f"experiment:{eid}", "label": f"Experiment {s['data'].get('experiment_id', eid)} (closed) · development summary",
                    "kind": "summary_only", "mode": "DEVELOPMENT (closed experiment)", "strategy": s["data"].get("experiment_id", eid),
                    "dates": s["data"].get("dates"), "feed": None, "trades": base.get("trades"),
                    "source": _rel(s["file"]), "recorded_cost_model": "base, stress, severe (stored)"})
    return out


# ---------------------------------------------------------------- cost scenarios

def model_from(half_spread_bp, slippage_bp, sell_fee_bp, commission=0.0, name="custom") -> C.CostModel:
    vals = [_num(v) for v in (half_spread_bp, slippage_bp, sell_fee_bp, commission)]
    if any(v is None or v < 0 for v in vals) or any(v > MAX_BP for v in vals[:3]) or vals[3] > 1000:
        raise BenchError(f"cost inputs must be numbers from 0 to {MAX_BP:g} bp (commission 0 to $1000 per order)")
    return C.CostModel(name, half_spread_bp=vals[0], slippage_bp=vals[1], sell_fee_bp=vals[2], commission_per_order=vals[3])


def _model_dict(m: C.CostModel) -> dict:
    return {"name": m.name, "half_spread_bp": m.half_spread_bp, "slippage_bp": m.slippage_bp,
            "sell_fee_bp": m.sell_fee_bp, "commission_per_order": m.commission_per_order}


def trade_costs(t: dict, m: C.CostModel) -> dict:
    """Cost of one round trip from PRE-COST reference prices, split into spread, slippage and fees.
    Spread + slippage + fees == gross - net, where net is the backtest's own close-out formula."""
    d, q, pe, px = t["direction"], t["shares"], t["entry_ref"], t["exit_ref"]
    net = _net_if_closed(m, d, q, pe, px)
    gross = d * q * (px - pe)
    per_unit = q * (pe + px) / 1e4                       # both sides' price impact per bp
    spread, slip = per_unit * m.half_spread_bp, per_unit * m.slippage_bp
    return {"gross": gross, "spread": spread, "slippage": slip, "fees": gross - net - spread - slip, "net": net}


def _rt_bp(m: C.CostModel) -> float:
    return 2 * m.per_side_bp + m.sell_fee_bp


def scenario(trades: list[dict], m: C.CostModel | None, recorded_model: C.CostModel | None) -> dict:
    """Per-trade results for one scenario. m=None means the recorded results as stored."""
    rows, method = [], None
    for t in trades:
        if m is None:
            if t["recorded_net"] is None:
                rows.append(None)
                continue
            g = t["recorded_gross"]
            c = t["recorded_costs"] if t["recorded_costs"] is not None else (None if g is None else g - t["recorded_net"])
            rows.append({"gross": g, "spread": None, "slippage": None, "fees": None, "costs": c, "net": t["recorded_net"]})
            method = "recorded as stored"
            continue
        if not {"direction", "shares", "entry_ref", "exit_ref"} & set(t["missing"]):
            r = trade_costs(t, m)
            r["costs"] = r["gross"] - r["net"]
            rows.append(r)
            method = method or "repriced from pre-cost reference prices"
        elif recorded_model is not None and t["recorded_costs"] is not None and t["recorded_net"] is not None \
                and t["recorded_gross"] is not None and _rt_bp(recorded_model) > 0:
            k = _rt_bp(m) / _rt_bp(recorded_model)          # incremental: scale recorded costs, never add on top
            c = t["recorded_costs"] * k
            rows.append({"gross": t["recorded_gross"], "spread": None, "slippage": None, "fees": None, "costs": c,
                         "net": t["recorded_gross"] - c})
            method = "approximate: recorded costs scaled to this scenario (no pre-cost prices)"
        else:
            rows.append(None)
    if any(r is None for r in rows):
        return {"available": False, "reason": f"{sum(r is None for r in rows)} trade(s) lack the pre-cost prices or recorded "
                "costs needed to reprice this scenario", "method": None, "rows": rows}
    return {"available": True, "reason": None, "method": method, "rows": rows}


def _sum(rows, k):
    vals = [r[k] for r in rows]
    return None if any(v is None for v in vals) else sum(vals)


def metrics(trades: list[dict], sc: dict, start_equity: float) -> dict:
    if not sc["available"]:
        return {"available": False, "reason": sc["reason"]}
    rows = sc["rows"]
    n = len(rows)
    net = _sum(rows, "net")
    equity, peak, dd, dd_pct, curve = start_equity, start_equity, 0.0, 0.0, [{"i": 0, "date": None, "equity": start_equity}]
    for i, (t, r) in enumerate(zip(trades, rows), 1):
        equity += r["net"]
        peak = max(peak, equity)
        if peak - equity > dd:
            dd, dd_pct = peak - equity, (peak - equity) / peak
        curve.append({"i": i, "date": t["date"], "equity": equity})
    daily: dict[str, float] = {}
    for t, r in zip(trades, rows):
        daily[t["date"]] = daily.get(t["date"], 0.0) + r["net"]
    best_day = max(daily, key=daily.get) if daily else None
    wins = sum(v for v in daily.values() if v > 0)
    best = daily[best_day] if best_day else None
    return {"available": True, "method": sc["method"], "trades": n, "gross": _sum(rows, "gross"),
            "costs": _sum(rows, "costs"), "spread": _sum(rows, "spread"), "slippage": _sum(rows, "slippage"),
            "fees": _sum(rows, "fees"), "net": net, "avg_net_per_trade": net / n if n else None,
            "max_drawdown": dd, "max_drawdown_pct": dd_pct, "end_equity": equity, "curve": curve,
            "strongest_day": None if best_day is None else {
                "date": best_day, "net": best,
                "share_of_winning_day_profit": (best / wins) if best > 0 and wins > 0 else None,
                "net_without_it": net - best,
                "note": ("no winning day" if best <= 0 else
                         "best day's net as a share of all profit made on winning days (stays meaningful when the "
                         "total is zero or negative); net without it shows what the rest of the sample did")}}


# ---------------------------------------------------------------- one run, all scenarios

def _summary_view(run: dict) -> dict:
    s = _experiment_summary(run["id"].split(":", 1)[1])
    tiers, d = s["tiers"], s["data"]
    def col(name):
        t = tiers.get(name)
        if not t:
            return {"available": False, "reason": f"no stored {name} result"}
        n = t.get("trades")
        return {"available": True, "method": "stored result (not recomputed)", "trades": n, "gross": t.get("gross_pnl"),
                "costs": t.get("modeled_costs"), "spread": None, "slippage": None, "fees": None, "net": t.get("net_pnl"),
                "avg_net_per_trade": (t["net_pnl"] / n) if n and t.get("net_pnl") is not None else None,
                "max_drawdown": None, "max_drawdown_pct": t.get("max_drawdown", t.get("max_drawdown_end_of_day")),
                "net_return": t.get("net_return"), "curve": None, "strongest_day": None}
    bench = None
    if d.get("baseline_always_long"):
        b = d["baseline_always_long"]
        bench = {"name": "Always-long baseline (stored by the experiment)", "dates": d.get("dates"),
                 "assumptions": f"stored with this experiment's result (trading/experiment.py): same {b.get('sessions')} "
                                "sessions, entry/exit rules and risk limits; direction forced long on every session with a "
                                "valid signal (long-only filter off); BASE costs. Compare with the base column.",
                 "net": b.get("net_pnl"),
                 "net_return": b.get("net_return"), "trades": b.get("trades")}
    unavailable = ["trade table", "equity curve", "strongest-day concentration", "spread / slippage / fee split",
                   "custom cost assumptions (no trade-level pre-cost prices stored)", "maximum drawdown in dollars"]
    if not tiers.get("base", {}).get("gross_pnl"):
        unavailable += ["gross P&L", "modeled costs"]
    return {"scenarios": {"recorded": col("base") | {"label": "recorded (stored base run)"},
                          "base": col("base"), "stress": col("stress"), "custom": {"available": False,
                          "reason": "custom assumptions need trade-level pre-cost prices; this run stored summaries only"}},
            "unavailable_metrics": unavailable, "trades": [], "benchmark": bench, "start_equity": d.get("start_equity")}


def collect(run: str | None = None, half_spread_bp=None, slippage_bp=None, sell_fee_bp=None, commission=0.0) -> dict:
    runs = list_runs()
    out = {"label": LABEL, "runs": [{k: v for k, v in r.items()} for r in runs], "error": None, "selected": None,
           "tiers": {k: _model_dict(m) for k, m in TIERS.items()}, "thin_sample_below": THIN_SAMPLE}
    rid = run or "synthetic"
    sel = next((r for r in runs if r["id"] == rid), None)
    if sel is None or sel["kind"] == "refused":
        out["error"] = f"unknown or refused run: {rid}" if sel is None else f"refused: {sel['refused_reason']}"
        return out
    try:
        custom = model_from(C.STRESS.half_spread_bp if half_spread_bp in (None, "") else half_spread_bp,
                            C.STRESS.slippage_bp if slippage_bp in (None, "") else slippage_bp,
                            C.STRESS.sell_fee_bp if sell_fee_bp in (None, "") else sell_fee_bp,
                            commission if commission not in (None, "") else 0.0)
    except BenchError as exc:
        out["error"] = str(exc)
        return out
    res = {"run": sel, "custom_model": _model_dict(custom), "development_note":
           "Development evidence only. A positive figure here does not promote, approve or validate a strategy."}
    if sel["kind"] == "summary_only":
        res |= _summary_view(sel)
    else:
        if sel["id"] == "synthetic":
            trades, start, rec_name = _synthetic_trades(), SYNTHETIC["start_equity"], SYNTHETIC["cost_model"]
        else:
            r = next(x for x in _journal_runs(RESEARCH_ROOT) if x["id"] == sel["id"])
            trades, _, _ = _journal_trades(r["path"])
            with r["path"].open(newline="", encoding="utf-8") as f:
                first = next(csv.DictReader(f), {})
            start, rec_name = _num(first.get("equity_before")) or 0.0, r["prov"].get("cost_model")
        trades.sort(key=lambda t: t["date"] or "")
        rec_model = TIERS.get(rec_name)
        scen = {"recorded": scenario(trades, None, rec_model), "base": scenario(trades, C.BASE, rec_model),
                "stress": scenario(trades, C.STRESS, rec_model), "custom": scenario(trades, custom, rec_model)}
        res["scenarios"] = {k: metrics(trades, v, start) for k, v in scen.items()}
        res["scenarios"]["recorded"]["label"] = f"recorded ({rec_name or 'cost model not recorded'})"
        rec, base = res["scenarios"]["recorded"], res["scenarios"]["base"]
        res["reconciliation"] = None
        if rec_name == "base" and rec.get("available") and base.get("available"):
            diff = base["net"] - rec["net"]
            res["reconciliation"] = {"recorded_model": rec_name, "difference": diff, "ok": abs(diff) < 0.01,
                                     "note": "base scenario repriced from pre-cost prices reproduces the recorded net"
                                     if abs(diff) < 0.01 else "repriced base differs from the recorded net: check the record"}
        custom_rows = scen["custom"]["rows"]
        res["trades"] = [t | {"custom": r} for t, r in zip(trades, custom_rows)]
        res["unavailable_metrics"] = ([] if all(s.get("available") for s in res["scenarios"].values())
                                      else [f"{k}: {v['reason']}" for k, v in res["scenarios"].items() if not v.get("available")])
        res["benchmark"] = None
        res["start_equity"] = start
    n = sel.get("trades") or 0
    res["warnings"] = ([f"thin sample: {n} trades (fewer than {THIN_SAMPLE}); results can swing on a single trade"]
                       if n < THIN_SAMPLE else [])
    if sel["mode"] in ("SYNTHETIC", "DEMO_REPLAY"):
        res["warnings"].append("synthetic data: this run says nothing about real markets")
    missing = [t for t in res.get("trades", []) if t.get("missing")]
    if missing:
        res["warnings"].append(f"{len(missing)} trade(s) have missing fields: "
                               + "; ".join(f"{t['date']}: {', '.join(t['missing'])}" for t in missing[:10]))
    out["selected"] = res
    return out
