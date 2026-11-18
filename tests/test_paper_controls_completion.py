"""Completed paper-execution controls (milestone 2026-11-16), OFFLINE.

Protective stop from the average fill price · entry cutoff with a separate cleanup window · dry-run exclusion before
every paper write · quote validation with a recheck immediately before price-dependent writes · halted and expired
sessions keep observing.

Everything here is SYNTHETIC: the simulated Alpaca paper API over the fake broker, a synthetic instrument, a fake clock,
authorization files in pytest temporary folders (never config/). The values 1 %, 11:15, 5 s and the 10:30-11:30 window
are the owner's RECORDED choices (docs/PAPER_TEST_DECISION_SHEET.md) used here as test inputs only: they are not entered
in the runner's settings, and nothing here authorizes anything. Real outbound connections are blocked."""

import socket
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from tests import test_paper_session as T
from trading.execution_lab import ledger as L
from trading.execution_lab.fake_broker import FakeBroker
from trading.execution_lab.lab import Clock, Lab, stop_below, stop_from_fill_reasons
from trading.execution_lab.policy import ExecutionPolicy
from trading.paper_adapter import authorization as AUTH
from trading.paper_adapter import dryrun_exclusion as DRX
from trading.paper_adapter import quotes as QT
from trading.paper_adapter import session as S

UTC = timezone.utc


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("test attempted a real network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def writes_enabled(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("ORDER_SUBMISSION_ENABLED", "true")


def posts(tr, side=None):
    return [r for r in T.writes(tr) if r["method"] == "POST" and (side is None or r["body"]["side"] == side)]


def deletes(tr):
    return [r for r in T.writes(tr) if r["method"] == "DELETE"]


# =============================================================== 1. protective stop from the average fill price

def test_stop_is_rounded_down_to_the_cent_below_the_average_fill():
    assert stop_below(Decimal("100.01"), 1.0) == Decimal("99.00")          # 99.0099 -> 99.00 (never closer)
    assert stop_below(Decimal("100.2"), 1.0) == Decimal("99.19")           # 99.198 -> 99.19
    assert stop_below(Decimal("757.16"), 1.0) == Decimal("749.58")         # 749.5884 -> 749.58


def test_session_places_the_stop_one_percent_below_the_actual_fill_not_the_limit(tmp_path, writes_enabled):
    s, tr, b, w, _ = T.make(tmp_path)
    rep = s.run()
    assert rep["status"].startswith("COMPLETE (mechanics only)"), rep["status"]
    stop = next(r for r in posts(tr) if r["body"]["type"] == "stop")
    buy = posts(tr, "buy")[1]
    assert buy["body"]["limit_price"] == "100.11"                          # ask 100.01 x 1.001: the LIMIT
    assert stop["body"]["stop_price"] == "99.00"                           # fill 100.01 x 0.99 rounded down
    assert stop["body"]["stop_price"] != "99.11"                           # (the old limit-based value: 100.11 - 1%)
    note = next(n for n in rep["steps"] if n["step"] == "5 protective stop")
    assert note["avg_fill_price"] == 100.01 and note["stop_price"] == 99.0
    intent = next(e for e in s.ledger.events() if e["kind"] == "intent_created" and e["payload"].get("purpose") == "protect")
    assert intent["payload"]["stop_basis"] == "average fill price" and intent["payload"]["avg_fill_price"] == "100.01"


POL5 = ExecutionPolicy(order_type="limit", time_in_force="day", protection_method="stop_after_fill",
                       max_unprotected_seconds=60, unprotected_exceeded_action="block_and_alert",
                       unknown_escalation_seconds=120, cancel_confirm_timeout_seconds=60,
                       emergency_exposure_action="leave_for_owner", max_orders_per_session=5, max_shares_per_order=5,
                       max_notional_per_order=1000.0, label="SYNTHETIC TEST VALUE (not approved)")


def lab_with_entry(qty=3):
    b = FakeBroker()
    lab = Lab(L.Ledger(), b, Clock(T.T0), policy=POL5)
    r = lab.request_entry("SYN", qty, 100.0, 1.0)
    assert r["submitted"] is True, r
    return lab, b, r["order_id"]


def test_partial_fill_still_working_is_refused_then_protected_at_the_average_once_final():
    lab, b, cid = lab_with_entry(3)
    b.fill(cid, "E1", 1, 100.00)
    lab.poll()
    assert lab.state()["orders"][cid].state == L.PARTIALLY_FILLED
    r = lab.protect(cid, stop_pct=1.0)
    assert r["submitted"] is False and "ENTRY STILL WORKING (PARTIALLY_FILLED" in r["reasons"][0]
    b.fill(cid, "E2", 2, 100.30)
    lab.poll()
    r = lab.protect(cid, stop_pct=1.0)
    assert r["submitted"] is True
    stop = lab.state()["orders"][f"{cid}:stop1"]
    assert stop.qty == 3 and stop.ref_price == 99.19                      # avg (100 + 200.6) / 3 = 100.2 -> 99.198


def test_cancel_pending_after_partial_fill_is_refused_then_the_filled_part_is_protected():
    lab, b, cid = lab_with_entry(3)
    b.fill(cid, "E1", 1, 100.50)
    lab.poll()
    lab.cancel(cid, "test")
    assert lab.state()["orders"][cid].state == L.CANCEL_PENDING
    r = lab.protect(cid, stop_pct=1.0)
    assert r["submitted"] is False and "CANCEL_PENDING" in r["reasons"][0]
    b.confirm_cancel(cid, "cx1")
    lab.poll()
    assert lab.state()["orders"][cid].state == L.CANCELLED
    r = lab.protect(cid, stop_pct=1.0)
    stop = lab.state()["orders"][f"{cid}:stop1"]
    assert r["submitted"] is True and stop.qty == 1 and stop.ref_price == 99.49     # 100.50 x 0.99 = 99.495 -> 99.49


def _view(**kw):
    base = dict(order_id="e", symbol="SYN", side="buy", qty=Decimal(2), ref_price=100.0, purpose="entry")
    base.update(kw)
    return L.OrderView(**base)


def test_unsupported_or_unproven_fill_states_never_produce_a_stop():
    assert "ENTRY UNKNOWN" in stop_from_fill_reasons(_view(state=L.UNKNOWN), 1.0)[0]
    assert "nothing filled" in stop_from_fill_reasons(_view(state=L.CANCELLED, cancelled_qty=Decimal(2)), 1.0)[0]
    # FILLED by reconciliation but executions not recorded: the average is unknown
    assert "FILL RECORDS INCOMPLETE" in stop_from_fill_reasons(
        _view(state=L.FILLED, filled_qty=Decimal(2), notional=Decimal(200)), 1.0)[0]
    # CANCELLED: the broker says 1 filled, our executions show 2 (or the other way): refused
    assert "FILL RECORDS INCOMPLETE" in stop_from_fill_reasons(
        _view(state=L.CANCELLED, filled_qty=Decimal(1), cancelled_qty=Decimal(0), exec_ids=["x"],
              notional=Decimal(100)), 1.0)[0]
    for bad in (None, 0, 100, -1, True, "1"):
        assert "STOP DISTANCE INVALID" in stop_from_fill_reasons(_view(state=L.FILLED), bad)[0]
    assert "NOT AN ENTRY" in stop_from_fill_reasons(_view(side="sell", purpose="exit", state=L.FILLED), 1.0)[0]


def test_stop_setting_is_bound_to_the_written_authorization(tmp_path, writes_enabled):
    s, tr, *_ = T.make(tmp_path, auth_over={"stop_distance_pct": 2.0})
    assert any("AUTHORIZATION MISMATCH: stop_distance_pct" in r for r in s.base_reasons())
    assert s.run()["status"].startswith("NOT STARTED") and T.writes(tr) == []
    (tmp_path / "m").mkdir()
    s2, tr2, *_ = T.make(tmp_path / "m", auth_over={"stop_distance_pct": None})
    assert any("stop_distance_pct must be a positive number" in r for r in s2.base_reasons())
    assert T.writes(tr2) == []


def test_unset_new_settings_block_every_write():
    blank = S.TestSettings()
    assert {"stop_distance_pct", "entry_cutoff_et", "max_quote_age_seconds"} <= set(blank.missing())
    assert S.APPROVED_SETTINGS.entry_cutoff_et == "11:15" and S.APPROVED_SETTINGS.max_quote_age_seconds == 5.0


# =============================================================== 2. entry cutoff 11:15 ET, cleanup until 11:30 ET

def auth_for(day, window="10:30-11:30", cutoff="11:15"):
    return {"session_date": day, "window_et": window, "entry_cutoff_et": cutoff}


def test_cutoff_boundary_one_microsecond_before_and_exactly_at_11_15():
    a = auth_for("2030-06-03")                                            # EDT: 11:15 ET = 15:15 UTC
    assert AUTH.entry_cutoff_reasons(a, datetime(2030, 6, 3, 15, 14, 59, 999999, tzinfo=UTC), "11:15") == []
    r = AUTH.entry_cutoff_reasons(a, datetime(2030, 6, 3, 15, 15, tzinfo=UTC), "11:15")
    assert r and r[0].startswith("ENTRY CUTOFF PASSED")
    assert AUTH.entry_cutoff_reasons(a, datetime(2030, 6, 3, 15, 29, 59, tzinfo=UTC), "11:15")


def test_cutoff_uses_the_session_dates_time_zone_rules_standard_and_daylight():
    assert AUTH.et_time_on("2030-06-03", "11:15") == datetime(2030, 6, 3, 15, 15, tzinfo=UTC)     # EDT, UTC-4
    assert AUTH.et_time_on("2030-11-18", "11:15") == datetime(2030, 11, 18, 16, 15, tzinfo=UTC)   # EST, UTC-5
    assert AUTH.et_time_on("2030-03-08", "11:15") == datetime(2030, 3, 8, 16, 15, tzinfo=UTC)     # Friday before DST
    assert AUTH.et_time_on("2030-03-11", "11:15") == datetime(2030, 3, 11, 15, 15, tzinfo=UTC)    # Monday after DST
    a = auth_for("2030-11-18")
    # 15:15 UTC is 10:15 EST: before the cutoff in November (it would be 11:15 under daylight time)
    assert AUTH.entry_cutoff_reasons(a, datetime(2030, 11, 18, 15, 15, tzinfo=UTC), "11:15") == []
    assert AUTH.entry_cutoff_reasons(a, datetime(2030, 11, 18, 16, 15, tzinfo=UTC), "11:15")


def test_cutoff_must_be_set_authorized_equal_and_inside_the_window():
    now = datetime(2030, 6, 3, 14, 45, tzinfo=UTC)
    assert "UNSET" in AUTH.entry_cutoff_reasons(auth_for("2030-06-03"), now, None)[0]
    assert "UNVERIFIABLE" in AUTH.entry_cutoff_reasons(None, now, "11:15")[0]
    assert "MISMATCH" in AUTH.entry_cutoff_reasons(auth_for("2030-06-03"), now, "11:20")[0]
    for bad in ("10:30", "11:31", "9:15", "25:00", "11-15"):
        r = AUTH.entry_cutoff_reasons(auth_for("2030-06-03", cutoff=bad), now, bad)
        assert r and "INVALID" in r[0], bad
    assert AUTH.entry_cutoff_reasons(auth_for("2030-06-03", cutoff="11:30"), now, "11:30") == []   # at the end: allowed


def test_after_the_cutoff_no_new_entry_is_sent_and_the_block_is_recorded(tmp_path, writes_enabled):
    def past_cutoff(w):
        w.t = max(w.t, datetime(2030, 6, 3, 15, 16, tzinfo=UTC))           # 11:16 ET
    s, tr, b, w, _ = T.make(tmp_path, world_kw={"on_sleep": past_cutoff})
    rep = s.run()
    assert len(posts(tr, "buy")) == 1                                      # step 1 only; step 4 never sent
    assert len(deletes(tr)) == 1                                           # step 3's cancel went out (before 11:15)
    assert "ENTRY CUTOFF PASSED" in rep["halted"]
    assert rep["status"].startswith("HALTED") and "flat" in rep["status"]
    blocked = [e for e in s.ledger.events() if e["kind"] == "blocked"]
    assert blocked and "ENTRY CUTOFF PASSED" in str(blocked[-1]["payload"])  # recorded at validation, nothing sent


def test_protective_stop_and_exits_continue_between_the_cutoff_and_the_window_end(tmp_path, writes_enabled):
    def after_fill(w):
        if any(o.status == "filled" and o.client_order_id.endswith(":0002") for o in w.b.orders.values()):
            w.t = max(w.t, datetime(2030, 6, 3, 15, 20, tzinfo=UTC))       # 11:20 ET: after the cutoff, before 11:30
    s, tr, b, w, _ = T.make(tmp_path, world_kw={"on_sleep": after_fill})
    rep = s.run()
    assert rep["status"].startswith("COMPLETE"), rep["status"]
    sells = posts(tr, "sell")
    assert [r["body"]["type"] for r in sells] == ["stop", "limit"]         # stop placed and exit sent after 11:15
    assert any("ENTRY CUTOFF PASSED" in r for r in s.write_reasons("entry"))
    assert not any("ENTRY CUTOFF" in r for r in s.write_reasons("cancel") + s.write_reasons("protect"))


# =============================================================== 3. dry-run exclusion

def snap(date="2030-06-03", **over):
    d = T.clean_dryrun(date)()["snapshot"]
    d.update(over)
    return d


@pytest.mark.parametrize("evidence,needle", [
    (None, "NOT CONFIGURED"),
    ("raise", "UNREADABLE (RuntimeError)"),
    ({"runner_processes": None, "snapshot": snap()}, "PROCESS TABLE UNREADABLE"),
    ({"runner_processes": [4242], "snapshot": snap()}, "RUNNER PROCESS ALIVE (pid 4242)"),
    ({"runner_processes": [], "snapshot": None}, "RECORDS UNREADABLE"),
    ({"runner_processes": [], "snapshot": snap(records_visible=False, available=False, note="app copy")}, "NOT VISIBLE"),
    ({"runner_processes": [], "snapshot": snap(available=False, note="no dry-run records yet")}, "UNAVAILABLE"),
    ({"runner_processes": [], "snapshot": snap(today={"date": "2030-06-04"})}, "AMBIGUOUS"),
    ({"runner_processes": [], "snapshot": snap(runner={"run_id": "r1", "alive": True, "session_date": "2030-06-03"})},
     "RUNNER ALIVE by its records"),
    ({"runner_processes": [], "snapshot": snap(runner={"run_id": "r1", "alive": None})}, "STATE AMBIGUOUS"),
    ({"runner_processes": [], "snapshot": snap(runner={"run_id": "r1", "alive": False, "session_date": "2030-06-03"})},
     "SESSION RECORDED FOR 2030-06-03"),
    ({"runner_processes": [], "snapshot": snap(today_decisions={"recorded": 3})}, "DECISIONS RECORDED"),
    ({"runner_processes": [], "snapshot": snap(today_decisions=None)}, "DECISION COUNT UNREADABLE"),
    ({"runner_processes": [], "snapshot": snap(recent_reports=[{"session_date": "2030-06-03"}])}, "REPORT EXISTS"),
    ({"runner_processes": [], "snapshot": snap(recent_reports="?")}, "REPORTS UNREADABLE"),
])
def test_dry_run_exclusion_refuses_on_conflict_and_on_unreadable_or_ambiguous_evidence(evidence, needle):
    if evidence == "raise":
        def fn():
            raise RuntimeError("store locked")
    else:
        fn = None if evidence is None else (lambda: evidence)
    r = DRX.reasons(fn, "2030-06-03")
    assert r and any(needle in x for x in r), r


def test_dry_run_exclusion_passes_only_on_clean_evidence_for_that_date():
    assert DRX.reasons(T.clean_dryrun(), "2030-06-03") == []
    assert DRX.reasons(T.clean_dryrun("2030-06-03"), "2030-06-04")         # evidence about another day: refused


def test_a_dry_run_started_mid_session_refuses_every_further_write_including_cleanup(tmp_path, writes_enabled):
    b = FakeBroker()
    clean = T.clean_dryrun()()

    def evidence():                     # a dry-run runner appears as soon as the first paper order is at the broker
        return {**clean, "runner_processes": [4242] if b.orders else []}
    s, tr, b, w, _ = T.make(tmp_path, broker=b, dryrun=evidence)
    pf_items = {i["check"]: i for i in s.preflight()["items"]}
    assert pf_items["no dry-run runner or dry-run session for the session date"]["ok"]
    rep = s.run()
    assert len(T.writes(tr)) == 1                                          # step 1's POST; nothing after the dry run began
    assert any("DRY-RUN RUNNER PROCESS ALIVE" in str(x) for x in rep["write_refusals"])
    assert rep["status"].startswith("INCOMPLETE")                         # the resting buy stays open: owner's to resolve
    assert any(o["order_id"].endswith(":0001") for o in rep["open_orders"])


def test_preflight_shows_the_dry_run_conflict_with_its_evidence_and_nothing_is_sent(tmp_path, writes_enabled):
    ev = {"runner_processes": [], "snapshot": snap(runner={"run_id": "today-run", "alive": False,
                                                           "session_date": "2030-06-03"})}
    s, tr, *_ = T.make(tmp_path, dryrun=lambda: ev)
    item = next(i for i in s.preflight()["items"] if i["check"].startswith("no dry-run runner"))
    assert not item["ok"] and "today-run" in item["evidence"]
    assert s.run()["status"].startswith("NOT STARTED") and T.writes(tr) == []


# =============================================================== 4. quote validation

NOW = datetime(2030, 6, 3, 14, 45, tzinfo=UTC)


def q(**over):
    raw = {"t": "2030-06-03T14:44:58.123456789Z", "bp": 99.99, "ap": 100.01, "bs": 100, "as": 200}
    raw.update(over)
    return raw


@pytest.mark.parametrize("raw,needle", [
    (None, "QUOTE MISSING"),
    (q(t=None), "TIMESTAMP INVALID"),
    (q(t="2030-06-03T14:44:58"), "TIMESTAMP INVALID"),                    # no time zone
    (q(t="yesterday"), "TIMESTAMP INVALID"),
    (q(bp=None), "bid price missing"),
    (q(ap="100.01"), "ask price missing"),                                # a string is not a number
    (q(bs=0), "bid size is 0.0"),
    (q(**{"as": -1}), "ask size is -1.0"),
    (q(bp=0), "bid price is 0.0"),
    (q(bp=100.01, ap=100.01), "QUOTE LOCKED"),
    (q(bp=100.02, ap=100.01), "QUOTE CROSSED"),
])
def test_incomplete_or_invalid_quotes_are_refused(raw, needle):
    quote, r = QT.parse("SYN", raw)
    assert quote is None and any(needle in x for x in r), r


def test_age_boundary_future_stale_wrong_symbol_and_unmeasured_clock():
    quote, r = QT.parse("SYN", q(t="2030-06-03T14:44:55Z"))
    assert r == []
    assert QT.check(quote, "SYN", NOW, 5) == []                             # exactly 5.000 s old: allowed
    assert "QUOTE STALE" in QT.check(quote, "SYN", NOW + timedelta(milliseconds=1), 5)[0]
    future, _ = QT.parse("SYN", q(t="2030-06-03T14:45:00.5Z"))
    assert QT.check(future, "SYN", NOW, 5)[0].startswith(QT.FUTURE_REASON)
    assert "WRONG SYMBOL" in QT.check(quote, "SPY", NOW, 5)[0]
    assert "OFFSET NOT MEASURED" in QT.check(quote, "SYN", None, 5)[0]
    for bad in (None, 0, -5, True):
        assert "MAXIMUM QUOTE AGE UNSET OR INVALID" in QT.check(quote, "SYN", NOW, bad)[0]
    nano, r = QT.parse("SYN", q())                                          # nanosecond timestamp from Alpaca
    assert r == [] and nano.t == datetime(2030, 6, 3, 14, 44, 58, 123456, tzinfo=UTC)


class ClockTransport:
    def __init__(self, broker_time=None, status=200, raise_exc=None):
        self.broker_time, self.status, self.raise_exc = broker_time, status, raise_exc

    def request(self, method, path, params=None, body=None):
        assert (method, path) == ("GET", "/v2/clock")
        if self.raise_exc:
            raise self.raise_exc
        return self.status, {"timestamp": self.broker_time, "is_open": True}


def test_quote_age_is_measured_on_the_broker_clock_with_the_measured_offset():
    local = NOW
    c = QT.ClockOffset()
    assert c.measure(ClockTransport("2030-06-03T10:45:03-04:00"), lambda: local) == []   # broker 3 s ahead of us
    assert c.offset_s == pytest.approx(3.0)
    quote, _ = QT.parse("SYN", q(t="2030-06-03T14:45:01Z"))                # stamped 1 s "in our future"
    assert QT.check(quote, "SYN", local, 5)[0].startswith(QT.FUTURE_REASON)   # local clock alone would refuse it
    assert QT.check(quote, "SYN", c.broker_now(local), 5) == []            # on the broker clock it is 2 s old
    c2 = QT.ClockOffset()
    c2.measure(ClockTransport("2030-06-03T14:44:57Z"), lambda: local)       # broker 3 s behind us
    old, _ = QT.parse("SYN", q(t="2030-06-03T14:44:53Z"))                  # 7 s by our clock, 4 s by the broker's
    assert QT.check(old, "SYN", local, 5) and QT.check(old, "SYN", c2.broker_now(local), 5) == []
    for tr in (ClockTransport("SIMULATED"), ClockTransport(None), ClockTransport("x", status=500),
               ClockTransport(raise_exc=TimeoutError("no answer"))):
        c3 = QT.ClockOffset()
        assert c3.measure(tr, lambda: local) and c3.offset_s is None and c3.broker_now(local) is None


def test_newest_quote_is_taken_from_the_latest_quote_response():
    body = {"symbol": "SPY", "quote": q()}
    assert QT.latest_from_response("SPY", body) == q()
    assert QT.latest_from_response("QQQ", body) is None
    assert QT.latest_from_response("SPY", {"symbol": "SPY"}) is None and QT.latest_from_response("SPY", []) is None


class _Resp:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


class _Http:
    def __init__(self, body):
        self.body, self.calls = body, []

    def get(self, url, headers, params, timeout):
        self.calls.append({"url": url, "params": dict(params or {})})
        return _Resp(self.body)


def test_latest_quote_request_is_one_data_host_get_with_an_explicit_feed_and_a_checked_symbol():
    from trading.alpaca_client import ReadOnlyAlpacaClient
    http = _Http({"symbol": "SPY", "quote": q()})
    client = ReadOnlyAlpacaClient("K-SYN", "S-SYN", http=http)
    assert QT.fetch_latest(client, "SPY", "iex") == {"symbol": "SPY", "quote": q()}
    assert http.calls == [{"url": "https://data.alpaca.markets/v2/stocks/SPY/quotes/latest", "params": {"feed": "iex"}}]
    for sym in ("spy", "SPY/../x", "", "SPY?x=1", "A" * 11, None):
        with pytest.raises(ValueError):
            QT.fetch_latest(client, sym, "iex")
    for feed in ("", None, "otc"):
        with pytest.raises(ValueError):
            QT.fetch_latest(client, "SPY", feed)
    assert len(http.calls) == 1                                              # refused before any request


@pytest.mark.parametrize("make_quote,needle", [
    (lambda w: (lambda: T.quote_at(w, age_s=30)), "QUOTE STALE"),                  # delayed data
    (lambda w: (lambda: T.quote_at(w, age_s=-2)), "QUOTE FROM THE FUTURE"),
    (lambda w: (lambda: T.quote_at(w, bid=100.01, ask=100.01)), "QUOTE LOCKED"),
    (lambda w: (lambda: None), "QUOTE MISSING"),
    (lambda w: (lambda: (_ for _ in ()).throw(TimeoutError("data host"))), "QUOTE UNAVAILABLE"),
])
def test_bad_quote_before_step_one_halts_with_nothing_sent(tmp_path, writes_enabled, make_quote, needle):
    s, tr, *_ = T.make(tmp_path, quote_fn=make_quote)
    rep = s.run()
    assert T.writes(tr) == [] and needle in rep["halted"], rep["halted"]
    assert rep["status"].startswith(("NOT STARTED", "HALTED"))


def test_quote_is_rechecked_immediately_before_the_order_is_sent(tmp_path, writes_enabled):
    """Valid when priced (4.5 s old) but 5.5 s old when the order would leave: refused at the write, nothing sent."""
    s, tr, b, w, _ = T.make(tmp_path, quote_fn=lambda w: (lambda: T.quote_at(w, age_s=4.5)))
    real = s.adapter.guard

    def slow_guard():
        w.t += timedelta(seconds=1)                                         # time passes between pricing and sending
        return real()
    s.adapter.guard = slow_guard
    rep = s.run()
    assert T.writes(tr) == []
    assert any("AT SEND TIME: QUOTE STALE" in str(x) for x in rep["write_refusals"])
    priced = next(n for n in rep["steps"] if n["step"] == "quote")
    assert priced["ok"] is True                                             # it WAS valid when priced


def test_a_write_outside_a_classified_order_is_refused(tmp_path, writes_enabled):
    s, tr, *_ = T.make(tmp_path)
    s.clock.measure(s.transport, s.now_fn)
    assert any("UNCLASSIFIED WRITE" in r for r in s.write_reasons(None))
    with pytest.raises(S.WriteRefused, match="UNCLASSIFIED WRITE"):
        s.write_gate()                                                      # no order in progress


def test_exit_prices_are_validated_too(tmp_path, writes_enabled):
    calls = {"n": 0}

    def quotes(w):
        def fn():
            calls["n"] += 1
            return T.quote_at(w, age_s=60 if calls["n"] >= 3 else 0)        # steps 1 and 4 fine, the exit's is stale
        return fn
    s, tr, *_ = T.make(tmp_path, quote_fn=quotes)
    rep = s.run()
    assert "QUOTE REFUSED before exit 1" in rep["halted"]
    assert [r["body"]["type"] for r in posts(tr, "sell")] == ["stop"]       # no exit sent on a stale quote
    assert rep["status"].startswith("INCOMPLETE")                          # 1 share held: never called flat


# =============================================================== 5. halted and expired sessions keep observing

def test_expired_session_keeps_observing_and_sends_nothing_after_expiry(tmp_path, writes_enabled):
    at_expiry = {}

    def expire_after_fill(w):
        if not at_expiry and any(o.status == "filled" and o.client_order_id.endswith(":0002")
                                 for o in w.b.orders.values()):
            w.t = datetime(2030, 6, 3, 15, 31, tzinfo=UTC)                  # past expires_utc (11:30 ET)
            at_expiry["writes"] = len(T.writes(w.tr))
    s, tr, b, w, _ = T.make(tmp_path, world_kw={"on_sleep": expire_after_fill}, observe_cycles=4)
    w.tr = tr
    rep = s.run()
    assert len(T.writes(tr)) == at_expiry["writes"]                         # nothing sent after expiry
    assert rep["observation"]["cycles"] == 4 and "OUTSTANDING" in rep["observation"]["ended"]
    assert rep["status"].startswith("INCOMPLETE") and rep["positions"]["SYN"]["qty_exact"] == "1"
    assert sum(1 for e in s.ledger.events() if e["kind"] in ("reconciliation_complete", "reconciliation_incomplete")) >= 4
    assert any("AUTHORIZATION EXPIRED" in str(x) for x in rep["write_refusals"])


def test_observation_resolves_when_the_owner_closes_the_position_and_reconciliation_agrees(tmp_path, writes_enabled):
    """A halted session with a held share: it keeps observing; once the share is gone at the broker AND the ledger
    agrees, observation ends as resolved. A foreign manual trade stays a discrepancy, so this uses no manual trade:
    the exit the session itself sent fills late."""
    holder = {}

    def late_exit_fill(w):              # the still-working exit fills only once the session is observing
        if not any(n["step"] == "observing" for n in holder["s"].notes):
            return
        for cid, o in w.b.orders.items():
            if ":exit" in cid and o.status == "accepted":
                w.b.fill(cid, "LATE", o.qty, 99.95)
    s, tr, b, w, _ = T.make(tmp_path, world_kw={"exits_fill": False, "on_sleep": late_exit_fill}, observe_cycles=10)
    holder["s"] = s
    rep = s.run()
    assert rep["observation"]["ended"].startswith("resolved"), rep["observation"]
    assert rep["positions"] == {} and rep["status"].startswith("HALTED") and "flat" in rep["status"]


def test_owner_interrupt_during_observation_is_reported_never_silent(tmp_path, writes_enabled):
    holder = {}

    def interrupt_when_observing(w):
        if any(n["step"] == "observing" for n in holder["s"].notes):
            raise KeyboardInterrupt
    s, tr, b, w, _ = T.make(tmp_path, world_kw={"exits_fill": False, "on_sleep": interrupt_when_observing},
                            observe_cycles=None)
    holder["s"] = s
    rep = s.run()
    assert rep["observation"]["ended"].startswith("STOPPED BY THE OWNER")
    assert rep["status"].startswith("INCOMPLETE")
    assert rep["steps"][-1]["step"] == "observation_ended"
