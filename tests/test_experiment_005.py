"""Experiment 005 A0 counts. SYNTHETIC closes and minutes only: never evidence of market behaviour or performance."""

import pytest

from trading import experiment_005 as x


def series(n_up=210, tail=()):
    """Synthetic daily closes: a steady climb (uptrend) then the given tail; dates are fake but sortable."""
    vals = [100 + i * 0.1 for i in range(n_up)] + list(tail)
    return [(f"2016-{1 + i // 28:02d}-{1 + i % 28:02d}", v) for i, v in enumerate(vals)]


def test_signal_needs_three_lower_closes_and_the_uptrend():
    up = series(tail=(125, 124.5, 124.0, 123.5))                 # 3 lower closes, still above the 200-day average
    s = x.signals({"SPY": up}, dev=("2016-01-01", "2099-01-01"))
    assert [r["t"] for r in s] == [up[-1][0]]
    two = series(tail=(125, 124.5, 124.0))                       # only 2 lower closes after the peak
    assert x.signals({"SPY": two}, dev=("2016-01-01", "2099-01-01")) == []
    crash = series(tail=(125, 110, 100, 90))                     # 3 lower closes but below the average
    assert x.signals({"SPY": crash}, dev=("2016-01-01", "2099-01-01")) == []


def test_largest_decline_wins_then_fixed_order():
    a = series(tail=(125, 124.5, 124.0, 123.5))
    b = series(tail=(125, 123, 122, 121))                        # bigger 3-session decline
    s = x.signals({"SPY": a, "QQQ": b}, dev=("2016-01-01", "2099-01-01"))
    assert s[-1]["symbol"] == "QQQ"
    s = x.signals({"QQQ": a, "SPY": a}, dev=("2016-01-01", "2099-01-01"))
    assert s[-1]["symbol"] == "SPY"                              # tie: SPY before QQQ


def test_entry_limit_rounds_up_and_needs_a_low_at_or_below_it():
    m = {"09:59": (99.9, 100.00), "10:03": (99.95, 100.1)}
    e = x.entry(m, 0.0001)
    assert e["limit"] == 100.01 and e["filled"] and e["fill_minute"] == "10:03"
    assert not x.entry({"09:59": (99.9, 100.0), "10:05": (100.02, 100.2)}, 0.0001)["filled"]
    assert x.entry({"10:00": (1, 1)}, 0.0001)["reason"] == "no 09:59 bar"


def test_bounds_block_signals_differently(monkeypatch):
    # signals on 4 consecutive sessions; every entry fills
    monkeypatch.setattr(x, "DEV", ("2016-01-01", "2099-01-01"))
    up = series(tail=(130, 129, 128, 127, 126, 125, 124, 123))
    sig = x.signals({"SPY": up}, dev=x.DEV)
    assert len(sig) == 5
    fill = lambda sym, day: {"09:59": (1.0, 1.0), "10:00": (0.5, 1.0)}
    r = x.count({"SPY": up}, fill, 0.0001)
    assert r["maximum"]["fills"] == 4                            # the last signal has no next session
    assert r["minimum"]["fills"] == 1                            # one 5-session hold blocks the rest
    assert r["a0"] == "FAIL (BELOW MINIMUM SAMPLE)"


def test_lock_refuses_changed_spec(tmp_path):
    (tmp_path / "SPEC.md").write_text("changed", encoding="utf-8")
    (tmp_path / "SPEC_LOCK.json").write_text('{"spec_sha256": "%s", "data_sha256": {}}' % ("0" * 64), encoding="utf-8")
    with pytest.raises(x.LockError):
        x.check_lock(tmp_path, tmp_path)


def test_real_lock_matches_and_no_order_code():
    assert x.check_lock()["experiment_id"] == "005_etf_pullback_swing"
    src = open(x.__file__, encoding="utf-8").read()
    for w in ("alpaca_client", "paper_adapter", "/v2/orders", "APCA_API", "urlopen"):
        assert w not in src


# ---------------------------------------------------------------- replay (O4); SYNTHETIC bars only

DEC = lambda day: "15:54"


def day_bars(close=100.0, low=None, dec_close=None, fill_low=99.0):
    """A synthetic session: 09:59 close 100, a 10:00 bar that fills, flat bars to 15:54."""
    m = {"09:59": (99.9, 100.0), "10:00": (fill_low, 100.0)}
    for h in range(11, 16):
        m[f"{h}:00"] = (low if low is not None else 99.5, close)
    m["15:54"] = (low if low is not None else 99.5, dec_close if dec_close is not None else close)
    return m


def sessions(n=10, close=100.0, opens=None):
    return [(f"2016-03-{i + 1:02d}", (opens or {}).get(i, close), close) for i in range(n)]


def test_early_exit_when_close_beats_the_five_day_average():
    ss = sessions()
    mins = {ss[5][0]: day_bars(dec_close=101.0)}
    t = x.trade("SPY", ss, 5, lambda s, d: mins.get(d, {}), 0.0001, 0.02, DEC)
    assert t["reason"] == "early" and t["exit_day"] == ss[5][0]
    assert t["limit"] == 100.01 and t["stop"] == 96.0
    assert t["net"] == pytest.approx(t["qty"] * (101.0 * 0.9999 - 100.01) - 0.02)


def test_time_exit_on_the_fifth_session_and_stop_and_gap():
    ss = sessions()
    flat = {d: day_bars(dec_close=99.0) for d, _, _ in ss}
    t = x.trade("SPY", ss, 3, lambda s, d: flat.get(d, {}), 0.0001, 0.02, DEC)
    assert t["reason"] == "time" and t["exit_day"] == ss[7][0]
    stop = dict(flat); stop[ss[4][0]] = day_bars(low=95.0, dec_close=99.0)
    t = x.trade("SPY", ss, 3, lambda s, d: stop.get(d, {}), 0.0001, 0.02, DEC)
    assert t["reason"] == "stop" and t["exit_px"] == pytest.approx(96.0 * 0.9999)
    gss = sessions(opens={5: 90.0})
    t = x.trade("SPY", gss, 3, lambda s, d: flat.get(d, {}), 0.0001, 0.02, DEC)
    assert t["reason"] == "gap" and t["exit_px"] == pytest.approx(90.0 * 0.9999)


def test_missing_decision_bar_is_unresolved_and_scored_at_the_worst_low():
    ss = sessions()
    mins = {ss[3][0]: day_bars(dec_close=99.0, low=98.0)}
    nodec = {"09:59": (99.9, 100.0), "10:00": (99.0, 100.0), "12:00": (97.5, 99.0)}
    mins[ss[3][0]] = nodec
    t = x.trade("SPY", ss, 3, lambda s, d: mins.get(d, {}), 0.0001, 0.02, DEC)
    assert t["reason"] == "unresolved" and t["move_bp"] == 0.0
    assert t["net"] == pytest.approx(t["qty"] * (97.5 * 0.9999 - 100.01) - 0.02)


def test_rules_fail_on_concentration_and_pass_otherwise():
    mk = lambda net, y="2017": {"net": net, "move_bp": 100.0, "entry_day": f"{y}-01-01", "reason": "early"}
    good = [mk(0.05, y) for y in ("2016", "2017", "2018", "2019", "2020", "2021") for _ in range(12)]
    r = x.rules(good, good, [mk(0.0)])
    assert r["verdict"].startswith("DEVELOPMENT PASS")
    lucky = [mk(-0.01) for _ in range(70)] + [mk(5.0), mk(0.1), mk(0.1)]
    assert not x.rules(lucky, lucky, [mk(0.0)])["pass"]["A4"]
