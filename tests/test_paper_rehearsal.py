"""Read-only paper rehearsal, OFFLINE: a fake transport and synthetic records only. Nothing contacts a broker."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from trading.execution_lab import intended_account
from trading.execution_lab import scenarios as X
from trading.paper_adapter import rehearsal as R
from trading.paper_adapter.alpaca_orders import LocallyRefused

NOW = datetime(2030, 6, 3, 15, 0, 0, tzinfo=timezone.utc)
ACCT = "synthetic-account-1"
REF = intended_account.account_ref(ACCT)
FLAT = "flat-account comparison (no executed orders exist to reconcile)"
LEDGER = "session-ledger exposure comparison (positions and open orders)"


class Fake:
    host = "https://paper-api.alpaca.markets"

    def __init__(self, *, is_open=False, account=None, positions=(), orders=(), fail=()):
        self.sent = []
        self.answers = {
            "/v2/account": (200, account or {"id": ACCT, "status": "ACTIVE", "trading_blocked": False,
                                             "account_blocked": False, "cash": "100000"}),
            "/v2/clock": (200, {"timestamp": NOW.isoformat(), "is_open": is_open,
                                "next_open": "2030-06-04T13:30:00Z", "next_close": "2030-06-03T20:00:00Z"}),
            "/v2/positions": (200, list(positions)),
            "/v2/orders": (200, list(orders)),
        }
        self.fail = set(fail)

    def request(self, method, path, params=None, body=None):
        self.sent.append((method, path))
        if path in self.fail:
            raise TimeoutError("no usable response")
        return self.answers[path]


def quote(age_s=1.0, **kw):
    q = {"t": (NOW - timedelta(seconds=age_s)).isoformat().replace("+00:00", "Z"), "bp": 500.0, "ap": 500.01,
         "bs": 3, "as": 4}
    return lambda: q | kw


def run(t, **kw):
    kw.setdefault("intended", (REF, "confirmed (synthetic)"))
    kw.setdefault("quote_fn", quote())
    return R.rehearse(t, now_fn=lambda: NOW, symbol="SPY", max_quote_age_s=5.0, **kw)


def by(rep):
    return {i["check"]: i for i in rep["items"]}


def test_market_closed_flat_account_passes_without_judging_the_quote():
    t = Fake(is_open=False)
    rep = run(t)
    assert rep["overall"].startswith("PASS (market closed")
    assert by(rep)["quote validity and freshness"]["result"] == R.MARKET_CLOSED
    assert by(rep)[FLAT]["result"] == R.PASS
    assert all(m == "GET" for m, _ in t.sent) and len(t.sent) <= R.MAX_REQUESTS
    assert "NOT an order-mechanics test" in rep["label"]


def test_open_market_fresh_quote_passes_and_stale_quote_fails():
    assert run(Fake(is_open=True))["overall"] == "PASS"
    rep = run(Fake(is_open=True), quote_fn=quote(age_s=30))
    assert by(rep)["quote validity and freshness"]["result"] == R.FAIL and rep["overall"] == R.FAIL
    rep = run(Fake(is_open=True), quote_fn=quote(bp=500.01))          # locked quote
    assert by(rep)["quote validity and freshness"]["result"] == R.FAIL


def test_wrong_account_fails_but_an_unreachable_account_is_unavailable():
    rep = run(Fake(account={"id": "another", "status": "ACTIVE", "trading_blocked": False, "account_blocked": False}))
    assert by(rep)["intended account: owner-confirmed reference, ACTIVE, unblocked"]["result"] == R.FAIL
    rep = run(Fake(fail={"/v2/account"}))
    assert by(rep)["intended account: owner-confirmed reference, ACTIVE, unblocked"]["result"] == R.UNAVAILABLE
    assert rep["overall"] == R.UNAVAILABLE


def test_unavailable_clock_and_quote_are_not_failures():
    rep = run(Fake(fail={"/v2/clock"}))
    assert by(rep)["broker clock and offset"]["result"] == R.UNAVAILABLE
    assert by(rep)["quote validity and freshness"]["result"] == R.NOT_RUN       # age cannot be judged without a clock

    def down():
        raise ConnectionError("data host unreachable")
    rep = run(Fake(is_open=True), quote_fn=down)
    assert by(rep)["quote validity and freshness"]["result"] == R.UNAVAILABLE


def test_unexpected_exposure_fails_and_is_reconciled_against_a_flat_local_side():
    t = Fake(positions=[{"symbol": "SPY", "qty": "3"}],
             orders=[{"client_order_id": "manual-1", "symbol": "SPY", "side": "sell", "qty": "3", "status": "new"}])
    rep = run(t)
    assert by(rep)["positions and open orders"]["result"] == R.FAIL
    d = by(rep)[FLAT]["discrepancies"]
    assert any("position SPY" in x for x in d) and any("manual-1" in x for x in d)


def test_session_ledger_exposure_is_matched_read_only():
    events = X.run("s14")["events"]                    # synthetic: 20 SYN held, protective stop open
    stop = next(e["order_id"] for e in events if e["order_id"] and e["order_id"].endswith(":stop1"))
    t = Fake(positions=[{"symbol": "SYN", "qty": "20"}],
             orders=[{"client_order_id": stop, "symbol": "SYN", "side": "sell", "qty": "20", "status": "new"}])
    rep = run(t, ledgers=[events])
    assert by(rep)[LEDGER]["result"] == R.PASS
    rep = run(Fake(), ledgers=[events])                # broker flat, ledger expects exposure
    assert by(rep)[LEDGER]["result"] == R.FAIL


def test_get_only_refuses_writes_before_the_transport_and_is_bounded():
    t = Fake()
    g = R.GetOnly(t, max_requests=2)
    for m in ("POST", "DELETE", "PATCH"):
        with pytest.raises(LocallyRefused):
            g.request(m, "/v2/orders", body={"symbol": "SPY"})
    with pytest.raises(LocallyRefused):
        g.request("GET", "/v2/orders", body={"x": 1})
    assert t.sent == []
    g.request("GET", "/v2/clock")
    g.request("GET", "/v2/clock")
    with pytest.raises(LocallyRefused):
        g.request("GET", "/v2/clock")
    assert len(t.sent) == 2


def test_rehearsal_code_has_no_write_call_and_no_session_records():
    root = Path(__file__).resolve().parents[1]
    src = (root / "trading/paper_adapter/rehearsal.py").read_text(encoding="utf-8")
    assert '"POST"' not in src and '"DELETE"' not in src and ".submit(" not in src and "request_cancel" not in src
    assert "Ledger(" not in src
    main = (root / "trading/paper_adapter/__main__.py").read_text(encoding="utf-8")
    body = main[main.index("def rehearse()"):main.index("def _session(")]
    assert "write_gate=_refuse_write" in body and "mode=ro" in body and "L.Ledger(" not in body
    assert 'REHEARSAL_SUBDIR = "paper_rehearsal"' in main


# ---- verification before the first network run (owner request 2026-11-18) ----------------------------------------

def test_order_flags_enabled_still_cannot_send_and_the_report_says_why(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("ORDER_SUBMISSION_ENABLED", "true")
    t = Fake()
    rep = run(t)
    assert all(m == "GET" for m, _ in t.sent)
    g = R.GetOnly(t)
    for m in ("POST", "DELETE"):
        with pytest.raises(LocallyRefused):
            g.request(m, "/v2/orders")
    assert all(m == "GET" for m, _ in t.sent)
    assert "structural" in rep["write_capability"]["cannot_send_orders"]
    assert "does not depend" in rep["write_capability"]["settings_status_not_relied_on"]


def test_launcher_write_gate_refuses_even_with_flags_and_never_reaches_the_network(monkeypatch):
    from trading.paper_adapter import __main__ as M
    from trading.paper_adapter import transport as T
    monkeypatch.setenv("TRADING_MODE", "paper")
    monkeypatch.setenv("ORDER_SUBMISSION_ENABLED", "true")

    class Opener:
        opened = []

        def open(self, req, timeout=None):
            self.opened.append(req.get_method())
            raise AssertionError("network reached")
    op = Opener()
    tr = T.PaperHttpTransport(write_gate=M._refuse_write, credentials=("KEY-SYNTH", "SECRET-SYNTH"), opener=op)
    for m, p in (("POST", "/v2/orders"), ("DELETE", "/v2/orders/abc-1")):
        with pytest.raises(T.TransportRefused):
            tr.request(m, p, body={"symbol": "SPY"} if m == "POST" else None)
    assert op.opened == []


def test_malformed_broker_quantities_are_unavailable_not_a_pass_or_a_crash():
    rep = run(Fake(positions=[{"symbol": "SPY", "qty": "not-a-number"}]))
    assert by(rep)["positions and open orders"]["result"] == R.UNAVAILABLE
    assert by(rep)["flat-account comparison"]["result"] == R.NOT_RUN
    rep = run(Fake(fail={"/v2/positions"}))
    assert by(rep)["positions and open orders"]["result"] == R.UNAVAILABLE


def test_cli_rehearsal_writes_only_its_own_record_and_exposes_no_credentials(tmp_path, monkeypatch):
    import json
    from trading.paper_adapter import __main__ as M
    from trading.paper_adapter import transport as T
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(M, "_refuse_inside_packaged_app", lambda: None)
    monkeypatch.setattr(M, "_quote_fn", lambda symbol, **kw: quote())
    monkeypatch.setattr(M, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(M.intended_account, "load", lambda path=None: (REF, "confirmed (synthetic)"))
    fake = Fake()

    class FakeTransport:
        host = Fake.host

        def __init__(self, *, write_gate, credentials=None, opener=None, timeout=10):
            self.write_gate, self.secret = write_gate, "SECRET-SYNTH-123"

        def __repr__(self):
            return "PaperHttpTransport(credentials=<hidden>)"

        def request(self, method, path, params=None, body=None):
            return fake.request(method, path, params, body)
    monkeypatch.setattr(T, "PaperHttpTransport", FakeTransport)
    out = M.rehearse()
    root = tmp_path / "TradingProject"
    assert not (root / "paper_mechanics").exists() or not list((root / "paper_mechanics").iterdir())
    assert not (root / "operations").exists()                      # acceptance records untouched (not even created)
    saved = list((root / M.REHEARSAL_SUBDIR).glob("rehearsal_*.json"))
    assert len(saved) == 1 and out["saved_to"] == str(saved[0])
    text = saved[0].read_text(encoding="utf-8")
    assert "SECRET-SYNTH" not in text and "KEY-SYNTH" not in text and "APCA" not in text
    assert json.loads(text)["requests"]["count"] <= R.MAX_REQUESTS
    assert all(m == "GET" for m, _ in fake.sent)


def test_rehearsal_quote_makes_one_attempt_even_when_rate_limited(monkeypatch):
    import trading.alpaca_client as AC
    from trading.paper_adapter import __main__ as M
    monkeypatch.setattr(AC, "load_credentials", lambda: ("KEY-SYNTH", "SECRET-SYNTH"))

    class R429:
        status_code, text = 429, "rate limited"

        def json(self):
            return {"message": "rate limited"}

    class Http:
        calls = 0

        def get(self, *a, **k):
            Http.calls += 1
            return R429()
    latest = M._quote_fn("SPY", retry_on_rate_limit=False, http=Http())
    with pytest.raises(RuntimeError, match="not retried"):
        latest()
    assert Http.calls == 1
    src = Path(M.__file__).read_text(encoding="utf-8")
    assert "_quote_fn(S.APPROVED_SETTINGS.symbol, retry_on_rate_limit=False)" in src[src.index("def rehearse()"):]
    assert "quote_fn=_quote_fn(S.APPROVED_SETTINGS.symbol), restart=restart" in src     # session unchanged


def test_request_accounting_covers_both_hosts_and_failed_attempts():
    t = Fake(is_open=True)
    rep = run(t)
    r = rep["requests"]
    assert (r["paper_host"], r["data_host"], r["count"], r["failed"]) == (5, 1, 6, 0)
    assert [c["host"] for c in r["log"]].count("data") == 1 and r["log"][-1]["outcome"] == "answered"
    assert all(c["method"] == "GET" for c in r["log"])

    def down():
        raise ConnectionError("data host unreachable")
    rep = run(Fake(is_open=True, fail={"/v2/clock"}), quote_fn=down)
    r = rep["requests"]
    assert r["failed"] == 2 and r["data_host"] == 1                 # a failed clock GET and a failed quote attempt
    assert {c["outcome"] for c in r["log"] if c["outcome"].startswith("failed")} == {"failed: TimeoutError",
                                                                                     "failed: ConnectionError"}


def test_the_bound_covers_data_host_attempts():
    g = R.GetOnly(Fake(), max_requests=1)
    g.request("GET", "/v2/clock")
    with pytest.raises(LocallyRefused):
        g.data_attempt(lambda: {"t": "x"}, "/v2/stocks/SPY/quotes/latest")
    assert [c["host"] for c in g.calls] == ["paper"]


def test_closed_market_freshness_is_unassessed_and_the_flat_check_is_not_order_reconciliation():
    rep = run(Fake(is_open=False))
    q = by(rep)["quote validity and freshness"]
    assert q["result"] == "UNASSESSED (market closed)" and "NOT ASSESSED" in q["evidence"]
    assert rep["overall"] == "PASS (market closed: quote freshness UNASSESSED)"
    assert "no executed order to reconcile" in by(rep)[FLAT]["scope"]
    assert "CLOSED" in by(rep)["market state read from the broker clock"]["evidence"]
