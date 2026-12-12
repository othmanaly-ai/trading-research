"""Experiment 009 shadow recorder. SYNTHETIC hourly bars only: never evidence of market behaviour or performance."""

import csv
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from trading import experiment_009 as x

M0 = datetime(2026, 12, 14, tzinfo=timezone.utc)


def bars(daily_prices: dict, lows: dict | None = None, skip_days: set = frozenset()) -> list[dict]:
    """Hourly bars at a flat price per UTC day (open = close = price), starting 8 days before M0."""
    out, t = [], M0 - timedelta(days=8)
    end = max(daily_prices) + timedelta(days=1)
    while t < end:
        d = t.date()
        if d not in skip_days:
            p = daily_prices[max(k for k in daily_prices if k <= t)]
            out.append({"t": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "o": p, "h": p, "l": (lows or {}).get(t, p), "c": p})
        t += timedelta(hours=1)
    return out


def prices(*levels):
    """levels[0] holds from M0-8d; each next level starts on the following Monday (M0, M0+7d, ...)."""
    return {M0 - timedelta(days=8): levels[0], **{M0 + timedelta(days=7 * i): v for i, v in enumerate(levels[1:])}}


def test_up_week_enters_holds_and_exits_with_costs():
    # synthetic: up into M0 (100 -> 110 at M0-1d), keep rising, then fall below the M+7 level -> out at M0+14d
    p = {M0 - timedelta(days=8): 100.0, M0 - timedelta(days=1): 110.0, M0: 110.0, M0 + timedelta(days=6): 120.0,
         M0 + timedelta(days=13): 105.0, M0 + timedelta(days=14): 105.0, M0 + timedelta(days=21): 105.0}
    rows = x.weeks(bars(p))
    assert [r["decision"] for r in rows[:2]] == ["in", "in"]
    assert rows[0]["action"] == "enter+hold" and rows[1]["action"] == "exit"
    qty = 10 / (110 * 1.0005) * (1 - 0.0025)
    mark = qty * 120
    assert float(rows[0]["net_documented"]) == pytest.approx(mark - 10, abs=1e-4)
    proceeds = qty * 105 * (1 - 0.0005) * (1 - 0.0025)
    assert float(rows[1]["net_documented"]) == pytest.approx(proceeds - mark, abs=1e-4)
    assert float(rows[1]["net_conservative"]) < float(rows[1]["net_documented"])
    assert rows[2]["decision"] == "out" and rows[2]["net_documented"] == "0.0000"


def test_stop_fires_at_the_stop_or_the_gap_open():
    p = {M0 - timedelta(days=8): 100.0, M0 - timedelta(days=1): 110.0, M0: 110.0, M0 + timedelta(days=7): 110.0,
         M0 + timedelta(days=14): 110.0}
    entry = 110 * 1.0005
    lows = {M0 + timedelta(days=2): entry * 0.80}                  # one hourly low 20 % under the entry
    r = x.weeks(bars(p, lows))[0]
    assert r["action"] == "enter+stopped" and r["exit_reason"] == "stop"
    qty = 10 / entry * (1 - 0.0025)
    assert float(r["net_documented"]) == pytest.approx(qty * entry * 0.85 * (1 - 0.0005) * (1 - 0.0025) - 10, abs=1e-4)


def test_two_missing_days_mean_out_and_incomplete_weeks_wait():
    p = prices(100.0, 120.0, 120.0)
    skip = {(M0 - timedelta(days=k)).date() for k in (3, 4)}
    rows = x.weeks(bars(p, skip_days=skip))
    assert rows[0]["decision"] == "out (missing data)" and rows[0]["missing_days"] == 2
    short = [b for b in bars(prices(100.0, 120.0)) if x._ts(b["t"]) < M0 + timedelta(days=7)]
    assert x.weeks(short) == []                                    # no price after M0+7d yet


def test_record_is_amend_only_and_flags_revisions(tmp_path, monkeypatch):
    spec = tmp_path / "SPEC.md"; spec.write_text("synthetic spec", encoding="utf-8")
    lock = tmp_path / "SPEC_LOCK.json"
    lock.write_text(json.dumps({"spec_sha256": hashlib.sha256(spec.read_bytes()).hexdigest()}), encoding="utf-8")
    monkeypatch.setattr(x, "SPEC", spec); monkeypatch.setattr(x, "LOCK", lock); monkeypatch.setattr(x, "RECORD", tmp_path / "w.csv")
    p = {M0 - timedelta(days=8): 100.0, M0 - timedelta(days=1): 110.0, M0: 110.0, M0 + timedelta(days=21): 110.0}
    full = bars(p)
    first = [b for b in full if x._ts(b["t"]) <= M0 + timedelta(days=7)]
    res = x.record(now=M0 + timedelta(days=7, hours=2), hourly=first)
    assert res["appended"] == ["2026-12-14"]
    before = (tmp_path / "w.csv").read_text(encoding="utf-8")
    revised = [{**b, "o": b["o"] * 1.01} if x._ts(b["t"]) == M0 else b for b in full]   # an upstream correction
    res = x.record(now=M0 + timedelta(days=21, hours=2), hourly=revised)
    assert res["revised_upstream"] == ["2026-12-14"] and res["appended"] == ["2026-12-21", "2026-12-28"]
    rows = list(csv.DictReader((tmp_path / "w.csv").open(encoding="utf-8")))
    assert (tmp_path / "w.csv").read_text(encoding="utf-8").startswith(before) and len(rows) == 3


def test_lock_mismatch_and_reserved_dates_refuse(tmp_path, monkeypatch):
    spec = tmp_path / "SPEC.md"; spec.write_text("changed", encoding="utf-8")
    lock = tmp_path / "SPEC_LOCK.json"; lock.write_text(json.dumps({"spec_sha256": "0" * 64}), encoding="utf-8")
    monkeypatch.setattr(x, "SPEC", spec); monkeypatch.setattr(x, "LOCK", lock)
    with pytest.raises(x.LockError):
        x.check_lock()
    with pytest.raises(ValueError):
        x.fetch_hourly(datetime(2026, 10, 30, tzinfo=timezone.utc), M0)


def test_real_lock_matches_and_module_has_no_order_code():
    assert len(x.check_lock()) == 64
    src = open(x.__file__, encoding="utf-8").read()
    for word in ("alpaca_client", "paper_adapter", "submit", "/v2/orders", "APCA_API"):
        assert word not in src
