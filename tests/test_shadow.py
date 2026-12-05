"""Offline SHADOW runner: SYNTHETIC bars and a SYNTHETIC fixed rule (not market data, not a strategy candidate)."""

import ast
from dataclasses import replace
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from trading import shadow as SH
from trading.backtest import DayData
from trading.costs import BASE
from trading.engine import CARRY, run_strategy
from trading.execution_lab.intents import IntentSource
from trading.execution_lab.ledger import Ledger
from trading.risk import OWNER_BASELINE_2026_11_03 as B
from trading.sessions import sessions_between
from trading.validate import bars_to_frame

MIN = pd.Timedelta(minutes=1)
SESSIONS = sessions_between(date(2026, 11, 20), date(2026, 12, 2))
S = {s.date: s for s in SESSIONS}
D = [date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 30), date(2026, 12, 1),
     date(2026, 12, 2)]
TIGHT = replace(B, daily_loss_limit=0.00002)


def bars(session, closes):
    """Synthetic bars from closes: open = previous close, high/low +/-0.01%."""
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        t = pd.Timestamp(session.open_utc) + i * MIN
        out.append({"t": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "o": prev, "h": max(prev, c) * 1.0001,
                    "l": min(prev, c) * 0.9999, "c": c, "v": 1_000_000, "n": 1, "vw": c})
        prev = c
    return out


def rise(session, after=None):
    """First 30 minutes rise 100 -> 100.29; then 100.3, or after(i)."""
    n = session.regular_minutes
    return [100 + 0.01 * i for i in range(30)] + [100.3 if after is None else after(i) for i in range(30, n)]


def fall(session):
    return [100 - 0.01 * i for i in range(session.regular_minutes)]


def scenario():
    """Six sessions: time exit, stop, no rise, a position whose last bars are missing (carry), then time exits."""
    b = {D[0]: bars(S[D[0]], rise(S[D[0]])),
         D[1]: bars(S[D[1]], rise(S[D[1]], lambda i: 100.3 if i < 90 else 99.0)),          # stop hit
         D[2]: bars(S[D[2]], fall(S[D[2]])),
         D[3]: bars(S[D[3]], rise(S[D[3]], lambda i: 100.3 + 0.001 * i))[:300],            # no bars after O+299
         D[4]: bars(S[D[4]], rise(S[D[4]])),
         D[5]: bars(S[D[5]], rise(S[D[5]], lambda i: 100.3 - 0.002 * i))}
    return b


def feed(runner, sessions_bars, repeat=1):
    for d in sorted(sessions_bars):
        for bar in sessions_bars[d]:
            for _ in range(repeat):
                runner.on_bar(bar)
        runner.close_session(str(d))


def new(path=None, limits=B, **kw):
    led = Ledger(str(path) if path else None)
    led.db.execute("PRAGMA synchronous=OFF")      # test speed only: every test closes the ledger before reopening it
    return SH.ShadowRunner(led, SESSIONS, SH.SyntheticFirstHalfHourRise(), limits=limits, **kw)


# ---------------------------------------------------------------- same decisions as the engine

@pytest.mark.parametrize("limits", [B, TIGHT], ids=["owner_baseline", "tight_daily_limit"])
def test_shadow_decisions_match_the_engine(limits):
    sb = scenario()
    r = new(limits=limits)
    feed(r, sb)
    days = {d: DayData(S[d], bars_to_frame(x), x[-1]["c"]) for d, x in sb.items()}
    res = run_strategy(days, SESSIONS, D[0], D[-1], SH.SyntheticFirstHalfHourRise(), BASE, limits, 100_000.0)
    ev = {(e["kind"], e["payload"]["session"]): e["payload"] for e in r.decisions() if e["kind"] != "bar_rejected"}
    for day in res.days:
        if day.session.date not in sb:                           # 2026-11-27 is not fed (no bars, no close)
            continue
        k = str(day.session.date)
        if day.trade is None:
            assert ev[("skip", k)]["reason"] == day.skip_reason
            assert ("entry", k) not in ev
            continue
        t, en, ex = day.trade, ev[("entry", k)], ev[("exit", k)]
        assert (en["entry_time"], en["entry_price"], en["shares"], en["binding_cap"]) == \
            (t.entry_time.isoformat(), t.entry_price, t.shares, t.binding_cap)
        assert (ex["exit_time"], ex["exit_price"], ex["reason"]) == (t.exit_time.isoformat(), t.exit_price,
                                                                      t.exit_reason)
        assert ex["net_pnl"] == pytest.approx(t.net_pnl, abs=1e-9)
    assert r.equity == pytest.approx(res.end_equity, abs=1e-9)
    assert r.risk.halted == res.halted and r.risk.max_drawdown_seen == pytest.approx(res.max_drawdown_intraday)
    reasons = {e["reason"] for k, e in ev.items() if k[0] in ("exit", "skip")}
    if limits is B:      # the scenario exercises every path
        assert {"time exit", "stop", "synthetic rule: no first-half-hour rise", f"time exit ({CARRY})"} <= reasons
    else:
        assert any(x.startswith("risk: daily loss limit") for x in reasons)


# ---------------------------------------------------------------- replay

def test_replay_of_recorded_bars_gives_byte_identical_decisions():
    live = new()
    feed(live, scenario())
    recorded = [e for e in live.ledger.events() if e["kind"] in SH.INPUT_KINDS]
    replay = new()
    for e in recorded:
        if e["kind"] == "bar":
            assert replay.on_bar(e["payload"]["bar"]) == "processed"
        else:
            replay.close_session(e["payload"]["session"])
    assert replay.decision_log() == live.decision_log() and len(live.decisions()) >= 10
    assert replay.state() == live.state()


# ---------------------------------------------------------------- duplicates

def test_duplicate_bars_never_create_duplicate_orders():
    clean = new()
    feed(clean, scenario())
    dup = new()
    sb = scenario()
    for d in sorted(sb):
        for i, bar in enumerate(sb[d]):
            dup.on_bar(bar)
            assert dup.on_bar(bar) == "duplicate"
            if i % 7 == 0:                                     # a revised copy of the same minute is a duplicate too
                assert dup.on_bar({**bar, "o": bar["o"] * 0.5, "l": 1.0, "c": 1.0}) == "duplicate"
        dup.close_session(str(d))
        dup.close_session(str(d))                              # a repeated close changes nothing
    assert dup.decision_log() == clean.decision_log()
    entries = [e for e in dup.decisions() if e["kind"] == "entry"]
    assert len(entries) == len({e["order_id"] for e in entries}) == 5
    n_bars = sum(len(x) for x in sb.values())
    assert len(dup.ledger.duplicates()) == n_bars + sum((len(x) + 6) // 7 for x in sb.values())


def test_late_and_outside_bars_are_rejected_and_recorded():
    r = new()
    sb = bars(S[D[0]], rise(S[D[0]]))
    for bar in sb[:40]:
        r.on_bar(bar)
    late = {**sb[10], "t": (pd.Timestamp(sb[10]["t"]) + pd.Timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert r.on_bar(late) == "late"
    assert r.on_bar({**sb[0], "t": "2026-11-23T22:00:00Z"}) == "outside"
    kinds = [e["kind"] for e in r.decisions()]
    assert kinds.count("bar_rejected") == 2 and kinds.count("entry") == 1


# ---------------------------------------------------------------- restart

def _split(sb, cut_session, cut_bar):
    first, rest = [], []
    for d in sorted(sb):
        for i, bar in enumerate(sb[d]):
            (first if (d, i) < (cut_session, cut_bar) else rest).append(("bar", bar))
        (first if d < cut_session else rest).append(("close", str(d)))
    return first, rest


def _play(r, items):
    for kind, x in items:
        r.on_bar(x) if kind == "bar" else r.close_session(x)


@pytest.mark.parametrize("cut", [(D[0], 100), (D[1], 31), (D[3], 299), (D[4], 0), (D[5], 389)],
                         ids=["position_open", "just_after_entry", "before_missing_tail", "carry_pending",
                              "last_bar"])
@pytest.mark.parametrize("limits", [B, TIGHT], ids=["owner_baseline", "tight_daily_limit"])
def test_restart_restores_position_and_risk_state(tmp_path, cut, limits):
    sb = scenario()
    first, rest = _split(sb, *cut)
    ref = new(limits=limits)
    _play(ref, first)
    a = new(tmp_path / "s.sqlite", limits=limits)
    _play(a, first)
    a.ledger.close()                                            # the process stops
    b = new(tmp_path / "s.sqlite", limits=limits)               # restart from the records
    assert b.state() == ref.state()
    assert not b.ledger.duplicates() and b.decision_log() == ref.decision_log()   # nothing re-appended
    _play(ref, rest)
    _play(b, rest)
    assert b.decision_log() == ref.decision_log() and b.state() == ref.state()


def test_crash_between_bar_and_decision_records_the_entry_once(tmp_path):
    sb = scenario()
    ref = new()
    feed(ref, sb)
    p = tmp_path / "s.sqlite"
    a = new(p)
    entry_bar = sb[D[0]][30]                                    # O+30: the entry bar
    for bar in sb[D[0]][:30]:
        a.on_bar(bar)
    a.crash_after_input = True
    with pytest.raises(SystemExit):
        a.on_bar(entry_bar)                                     # stored, but no decision recorded yet
    assert not [e for e in a.decisions() if e["kind"] == "entry"]
    a.ledger.close()
    b = new(p)
    assert [e["kind"] for e in b.decisions()].count("entry") == 1   # written on restart, from the stored bar
    assert b.on_bar(entry_bar) == "duplicate"
    for d in sorted(sb):
        for bar in sb[d][31 if d == D[0] else 0:]:
            b.on_bar(bar)
        b.close_session(str(d))
    assert b.decision_log() == ref.decision_log()


# ---------------------------------------------------------------- refusals and boundary

def test_ledger_from_another_fingerprint_is_refused(tmp_path):
    p = tmp_path / "s.sqlite"
    a = new(p)
    a.on_bar(bars(S[D[0]], rise(S[D[0]]))[0])
    a.ledger.close()
    with pytest.raises(SH.ShadowRefused, match="another fingerprint"):
        new(p, limits=TIGHT)


def test_unapproved_strategy_source_is_refused():
    with pytest.raises(SH.ShadowRefused, match="NO APPROVED ACTIVE STRATEGY"):
        new(source=IntentSource("strategy", "anything", "v1"))


def test_every_record_is_labelled_and_no_order_or_network_code_is_reachable():
    r = new()
    feed(r, scenario())
    assert all(e["payload"]["label"] == SH.LABEL for e in r.decisions())
    assert all(e["payload"]["would_have"] for e in r.decisions() if e["kind"] == "entry")
    tree = ast.parse(Path(SH.__file__).read_text(encoding="utf-8"))
    mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
        {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    banned = ("trading.alpaca_client", "trading.paper_adapter", "trading.execution_lab.lab",
              "trading.execution_lab.fake_broker", "requests", "urllib", "http", "socket", "trading.safety")
    assert not [m for m in mods if m and m.startswith(banned)], mods


# ---------------------------------------------------------------- bad bars never change position or equity

def _finite(x):
    import math
    if isinstance(x, dict):
        return all(_finite(v) for v in x.values())
    if isinstance(x, list):
        return all(_finite(v) for v in x)
    return not isinstance(x, float) or math.isfinite(x)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, None, "100.3"])
def test_non_finite_or_invalid_entry_price_is_recorded_and_never_used(tmp_path, bad):
    sb = bars(S[D[0]], rise(S[D[0]]))
    sb[30] = {**sb[30], "o": bad}                               # the O+30 entry bar
    r = new(tmp_path / "s.sqlite")
    for bar in sb[:31]:
        r.on_bar(bar)
    fail = [e for e in r.decisions() if e["kind"] == "data_failure"]
    assert len(fail) == 1 and fail[0]["payload"]["kept"] == {"equity": 100_000.0, "position": None}
    assert r.state()["position"] is None and r.equity == 100_000.0
    for bar in sb[31:]:
        r.on_bar(bar)
    r.close_session(str(D[0]))
    entry = next(e["payload"] for e in r.decisions() if e["kind"] == "entry")
    assert entry["entry_time"] == sb[31]["t"].replace("Z", "+00:00")   # the next valid bar in the window
    assert all(_finite(e["payload"]) for e in r.decisions()) and _finite(r.state())
    r.ledger.close()
    assert new(tmp_path / "s.sqlite").state() == r.state()      # the failure replays identically after a restart


@pytest.mark.parametrize("change", [{"c": float("nan")}, {"l": float("-inf")}, {"l": -5.0}, {"h": 1.0},
                                    {"v": -1}, {"o": 0.0}])
def test_bad_bar_while_a_position_is_open_keeps_position_and_equity(change):
    sb = bars(S[D[0]], rise(S[D[0]]))
    r = new()
    for bar in sb[:100]:
        r.on_bar(bar)
    before = r.state()
    assert before["position"] is not None
    bad = {**sb[100], **change}
    assert r.on_bar(bad) == "processed"
    after = r.state()
    assert after["position"] == before["position"] and after["equity"] == before["equity"]
    assert after["risk"] == before["risk"]
    fail = next(e["payload"] for e in r.decisions() if e["kind"] == "data_failure")
    assert fail["kept"]["position"] == before["position"] and fail["problems"]
    for bar in sb[101:]:
        r.on_bar(bar)
    ex = next(e["payload"] for e in r.decisions() if e["kind"] == "exit")
    assert ex["reason"] == "time exit" and _finite(ex) and _finite(r.state())


def test_bad_last_bar_carries_with_the_last_valid_close():
    sb = bars(S[D[0]], rise(S[D[0]]))
    sb[-1] = {**sb[-1], "o": float("nan")}                      # the C-1 exit bar is unusable
    r = new()
    for bar in sb:
        r.on_bar(bar)
    r.close_session(str(D[0]))
    assert r.state()["carry"]["mark"] == sb[-2]["c"] and r.equity == 100_000.0


# ---------------------------------------------------------------- the ledger is bound to the deciding code

def _ledger_with_one_session(p):
    a = new(p)
    for bar in bars(S[D[0]], rise(S[D[0]]))[:40]:
        a.on_bar(bar)
    n = len(a.ledger.events())
    a.ledger.close()
    return n


def test_changed_decision_logic_with_the_same_metadata_is_refused_before_any_record(tmp_path, monkeypatch):
    p = tmp_path / "s.sqlite"
    n = _ledger_with_one_session(p)
    original = SH.SyntheticFirstHalfHourRise.decide

    def altered(self, day):                                     # same name, version, params; different rule
        d = original(self, day)
        return SH.Decision(None, "never trades") if d.plan else d

    monkeypatch.setattr(SH.SyntheticFirstHalfHourRise, "decide", altered)
    with pytest.raises(SH.ShadowRefused, match="another fingerprint"):
        new(p)
    check = Ledger(str(p))
    assert len(check.events()) == n and not check.duplicates()  # nothing appended, not even a duplicate
    monkeypatch.setattr(SH.SyntheticFirstHalfHourRise, "decide", original)
    assert new(p).state()["position"] is not None              # the original code still restores it


def test_subclass_with_the_same_name_is_refused(tmp_path):
    p = tmp_path / "s.sqlite"
    _ledger_with_one_session(p)

    class Lookalike(SH.SyntheticFirstHalfHourRise):
        def decision_time(self, session):
            return pd.Timestamp(session.open_utc) + 31 * MIN

    with pytest.raises(SH.ShadowRefused, match="another fingerprint"):
        SH.ShadowRunner(Ledger(str(p)), SESSIONS, Lookalike())


def test_changed_instance_parameter_is_refused(tmp_path):
    p = tmp_path / "s.sqlite"
    _ledger_with_one_session(p)
    s = SH.SyntheticFirstHalfHourRise()
    s.minutes = 29                                              # params() would report it too; vars() catches it anyway
    with pytest.raises(SH.ShadowRefused, match="another fingerprint"):
        SH.ShadowRunner(Ledger(str(p)), SESSIONS, s)


def test_changed_class_constant_is_refused(tmp_path, monkeypatch):
    p = tmp_path / "s.sqlite"
    _ledger_with_one_session(p)
    monkeypatch.setattr(SH.SyntheticFirstHalfHourRise, "fallback_minutes", 3)
    with pytest.raises(SH.ShadowRefused, match="another fingerprint"):
        new(p)


# ---------------------------------------------------------------- restart in a fresh Python process

_CHILD = """
import json, sys
from tests.test_shadow import D, new, scenario
mode, path = sys.argv[1:]
r = new(path)
if mode == "write":
    for bar in scenario()[D[0]][:100]:                          # entry at O+30; the position is open at O+99
        r.on_bar(bar)
print(json.dumps({"fp": r.fp, "state": r.state(), "events": len(r.ledger.events()),
                  "duplicates": len(r.ledger.duplicates()), "log": r.decision_log().decode()}))
r.ledger.close()
"""


def _child(mode, path, seed):
    import json
    import os
    import subprocess
    import sys
    root = Path(__file__).resolve().parent.parent
    env = {**os.environ, "PYTHONHASHSEED": seed}               # different hash seeds: set and dict order must not matter
    out = subprocess.run([sys.executable, "-c", _CHILD, mode, str(path)], cwd=root, env=env, capture_output=True,
                         text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_restart_in_a_fresh_process_restores_the_open_position(tmp_path):
    p = tmp_path / "s.sqlite"
    first = _child("write", p, "1")
    assert first["state"]["position"] is not None and first["state"]["phase"] == "open"
    second = _child("reopen", p, "2")
    assert second["fp"] == first["fp"] == new().fp              # the same code and settings, three processes
    assert second["state"] == first["state"]
    assert second["events"] == first["events"] and second["duplicates"] == first["duplicates"] == 0
    assert second["log"] == first["log"]                        # no extra decision record was appended
