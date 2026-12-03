"""Strategy Test Bench (trading/dashboard/test_bench.py, GET /api/test-bench). SYNTHETIC fixtures only.
Expected values are worked by hand in the comments; they are never evidence about markets."""

import csv
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from trading import costs as C
from trading.dashboard import test_bench as B
from trading.journal import COLUMNS


def T(d="2030-01-02", side=1, q=100, pe=100.0, px=101.0, **kw):
    return {"date": d, "direction": side, "shares": q, "entry_ref": pe, "exit_ref": px, "exit_reason": "time exit",
            "recorded_gross": None, "recorded_costs": None, "recorded_net": None, "missing": []} | kw


def write_journal(root: Path, rows: list[dict], cost_model="base", mode="DEMO_REPLAY", name="syn"):
    d = root / mode.lower() / "20300101T000000Z"
    d.mkdir(parents=True, exist_ok=True)
    with (d / f"{name}_journal.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    (d / f"{name}_journal.provenance.json").write_text(json.dumps({"mode": mode, "feed": "synthetic", "cost_model": cost_model}))
    return f"journal:{mode.lower()}/20300101T000000Z/{name}"


def jrow(day, pe, px, q=100, side=1, model=C.BASE, equity=10_000.0, **over):
    """A journal row as the replay records it: fills include the model's costs, gross is from references."""
    net = B._net_if_closed(model, side, q, pe, px)
    gross = side * q * (px - pe)
    r = {"mode": "DEMO_REPLAY", "session_date": day, "decision": "enter", "signal_direction": side, "shares": q,
         "entry_reference": pe, "entry_fill": model.fill_price(pe, side), "exit_reference": px,
         "exit_fill": model.fill_price(px, -side), "gross_pnl": gross, "modeled_costs": gross - net, "net_pnl": net,
         "equity_before": equity}
    return r | over


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "RESEARCH_ROOT", tmp_path / "research")
    monkeypatch.setattr(B, "EXPERIMENT_ROOTS", {})
    return tmp_path / "research"


# ------------------------------------------------ hand-calculated costs

def test_one_trade_by_hand_at_stress_costs():
    # long 100 sh, 100.00 -> 101.00; STRESS: half-spread 1 bp, slippage 2 bp, sell fee 0.6 bp
    # gross = 100 x 1.00 = 100.00
    # spread   = 100 x (100 + 101) x 1 bp = 2.01 ; slippage = 100 x 201 x 2 bp = 4.02
    # exit fill = 101 x (1 - 3 bp) = 100.9697 ; sell fee = 100 x 100.9697 x 0.6 bp = 0.6058182
    # net = 100 - 2.01 - 4.02 - 0.6058182 = 93.3641818
    r = B.trade_costs(T(), C.STRESS)
    assert r["gross"] == pytest.approx(100.0)
    assert r["spread"] == pytest.approx(2.01) and r["slippage"] == pytest.approx(4.02)
    assert r["fees"] == pytest.approx(0.6058182) and r["net"] == pytest.approx(93.3641818)


def test_costs_turn_a_gross_winner_into_a_net_loser():
    # long 100 sh, 100.00 -> 100.04: gross = +4.00
    # BASE:   spread 1.0002, slippage 1.0002, fee 100 x 100.029996 x 0.3 bp = 0.30009 -> net +1.69951
    # STRESS: spread 2.0004, slippage 4.0008, fee 100 x 100.009988 x 0.6 bp = 0.60006 -> net -2.60126
    t = T(px=100.04)
    base, stress = B.trade_costs(t, C.BASE), B.trade_costs(t, C.STRESS)
    assert base["gross"] == pytest.approx(4.0) and base["net"] == pytest.approx(1.69951, abs=1e-5)
    assert stress["net"] == pytest.approx(-2.60126, abs=1e-5)
    m = B.metrics([t], B.scenario([t], C.STRESS, None), 10_000)
    assert m["gross"] > 0 > m["net"]


def test_drawdown_and_strongest_day_by_hand_when_the_total_is_negative():
    # zero-cost model so net = gross. Days: +30, -50, +10, -20 -> total -30
    # equity 10000 -> 10030 (peak) -> 9980 -> 9990 -> 9970: max drawdown 60 (10030 - 9970), 60/10030
    # best day +30; profit on winning days 30 + 10 = 40 -> share 0.75; net without it -60
    ts = [T("2030-01-02", px=100.30), T("2030-01-03", px=99.50), T("2030-01-06", px=100.10), T("2030-01-07", px=99.80)]
    m = B.metrics(ts, B.scenario(ts, C.ZERO, None), 10_000)
    assert m["net"] == pytest.approx(-30) and m["avg_net_per_trade"] == pytest.approx(-7.5)
    assert m["max_drawdown"] == pytest.approx(60) and m["max_drawdown_pct"] == pytest.approx(60 / 10030)
    sd = m["strongest_day"]
    assert sd["date"] == "2030-01-02" and sd["share_of_winning_day_profit"] == pytest.approx(0.75)
    assert sd["net_without_it"] == pytest.approx(-60)
    flat = [T(px=99.0)]
    assert B.metrics(flat, B.scenario(flat, C.ZERO, None), 1000)["strongest_day"]["share_of_winning_day_profit"] is None


# ------------------------------------------------ recorded baseline and double counting

def test_recorded_fills_keep_their_baseline_and_costs_are_not_counted_twice(root):
    rid = write_journal(root, [jrow("2030-01-02", 100, 100.04), jrow("2030-01-03", 100, 101)])
    s = B.collect(rid)["selected"]
    rec, base = s["scenarios"]["recorded"], s["scenarios"]["base"]
    assert base["method"] == "repriced from pre-cost reference prices"
    assert base["net"] == pytest.approx(rec["net"]) and s["reconciliation"]["ok"]
    assert base["net"] != pytest.approx(rec["net"] - rec["costs"])        # the double-counted figure
    # stress is applied once to the pre-cost prices, not added to the recorded base costs
    expected = sum(B.trade_costs(T(d, pe=100, px=px), C.STRESS)["net"] for d, px in (("a", 100.04), ("b", 101)))
    assert s["scenarios"]["stress"]["net"] == pytest.approx(expected)


def test_a_record_that_double_counted_its_costs_is_flagged(root):
    good = jrow("2030-01-02", 100, 101)
    bad = good | {"modeled_costs": 2 * good["modeled_costs"], "net_pnl": good["gross_pnl"] - 2 * good["modeled_costs"]}
    s = B.collect(write_journal(root, [bad]))["selected"]
    assert s["reconciliation"]["ok"] is False and "differs" in s["reconciliation"]["note"]


# ------------------------------------------------ missing trade-level data

def test_missing_pre_cost_prices_use_only_the_incremental_difference(root):
    r = jrow("2030-01-02", 100, 101) | {"entry_reference": "", "exit_reference": ""}
    s = B.collect(write_journal(root, [r]))["selected"]
    st = s["scenarios"]["stress"]
    # recorded BASE costs scaled by STRESS / BASE round trip (2x3 + 0.6) / (2x1 + 0.3) = 6.6 / 2.3
    assert st["method"].startswith("approximate") and st["costs"] == pytest.approx(r["modeled_costs"] * 6.6 / 2.3)
    assert st["net"] == pytest.approx(r["gross_pnl"] - r["modeled_costs"] * 6.6 / 2.3)
    assert any("entry_ref" in w for w in s["warnings"])


def test_scenario_unavailable_when_neither_prices_nor_recorded_costs_exist(root):
    r = jrow("2030-01-02", 100, 101) | {"entry_reference": "", "exit_reference": "", "modeled_costs": "", "gross_pnl": ""}
    s = B.collect(write_journal(root, [r]))["selected"]
    for k in ("base", "stress", "custom"):
        assert s["scenarios"][k]["available"] is False and "lack the pre-cost prices" in s["scenarios"][k]["reason"]
    assert s["scenarios"]["recorded"]["available"] and s["unavailable_metrics"]


def test_summary_only_run_names_the_unavailable_metrics(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "RESEARCH_ROOT", tmp_path / "none")
    d = tmp_path / "exp"
    d.mkdir()
    (d / "20300101T000000Z-abc.json").write_text(json.dumps({
        "experiment_id": "x-1", "period": "development", "dates": ["2016-01-04", "2021-12-31"], "start_equity": 1000,
        "results_by_cost": {"base": {"trades": 10, "net_pnl": -5.0, "net_return": -0.005, "max_drawdown": 0.01},
                            "stress": {"trades": 10, "net_pnl": -9.0, "net_return": -0.009, "max_drawdown": 0.02}}}))
    monkeypatch.setattr(B, "EXPERIMENT_ROOTS", {"001": d})
    s = B.collect("experiment:001")["selected"]
    assert s["scenarios"]["stress"]["net"] == -9.0 and s["scenarios"]["base"]["avg_net_per_trade"] == -0.5
    assert s["scenarios"]["custom"]["available"] is False and s["trades"] == []
    assert {"trade table", "equity curve", "strongest-day concentration", "gross P&L"} <= set(s["unavailable_metrics"])
    assert any("thin sample" in w for w in s["warnings"])


# ------------------------------------------------ boundaries

def test_historical_run_outside_development_is_refused(root):
    rid = write_journal(root, [jrow("2024-07-01", 100, 101) | {"mode": "HISTORICAL_REPLAY"}], mode="HISTORICAL_REPLAY")
    out = B.collect(rid)
    assert out["error"].startswith("refused") and out["selected"] is None


def test_synthetic_example_is_labelled_and_reconciles():
    s = B.collect()["selected"]
    assert s["run"]["mode"] == "SYNTHETIC" and any("synthetic" in w for w in s["warnings"])
    assert s["reconciliation"]["ok"] and "Development evidence only" in s["development_note"]


def test_bad_inputs_are_refused():
    for kw in ({"half_spread_bp": "-1"}, {"slippage_bp": "nan"}, {"sell_fee_bp": "999"}, {"half_spread_bp": "x"}):
        assert "cost inputs" in B.collect("synthetic", **kw)["error"]


def test_module_reads_only_and_never_touches_brokers_or_candidates():
    src = Path(B.__file__).read_text(encoding="utf-8")
    for bad in ("alpaca_client", "paper_adapter", "trading.operations", "requests", "urllib", "socket", "APCA_",
                "os.environ", "submit_order", ".write_text", "write_bytes", "candidates", "sector_stage_a",
                "run_backtest", "experiment import"):
        assert bad not in src, bad


def test_api_serves_the_bench(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_OPS_DIR", str(tmp_path / "ops"))
    from trading.dashboard.server import DEFAULT_CONFIG, create_server
    httpd, ctrl, stop = create_server(DEFAULT_CONFIG, 0, 3600, run_jobs=False, supervise_monitor=False)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/api/test-bench"
    try:
        with urllib.request.urlopen(base + "?run=synthetic&half_spread_bp=2&slippage_bp=3", timeout=60) as r:
            one = json.loads(r.read())
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(base + "?run=nope", timeout=60)
        assert err.value.code == 404
        with urllib.request.urlopen(base + "?run=synthetic&slippage_bp=-1", timeout=60) as r:
            assert "cost inputs" in json.loads(r.read())["error"]           # shown in the page, not an HTTP failure
    finally:
        stop.set(); httpd.shutdown(); httpd.server_close()
    assert one["selected"]["custom_model"]["half_spread_bp"] == 2.0
    assert one["selected"]["scenarios"]["custom"]["net"] < one["selected"]["scenarios"]["stress"]["net"]
