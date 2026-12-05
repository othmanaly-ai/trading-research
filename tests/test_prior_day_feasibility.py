"""Experiment 003 counts-only check: SYNTHETIC files only (not market data). Hand-counted calendar, 2016-01-08..22."""

import hashlib
import json
from datetime import date

import pytest

from trading import prior_day_feasibility as F

PERIOD = (date(2016, 1, 8), date(2016, 1, 22))
# Sessions in PERIOD: Jan 8, 11-15, 19-22 (Jan 18 holiday) = 10. Closes are synthetic.
CLOSES = {"2016-01-06": 100, "2016-01-07": 100, "2016-01-08": 99, "2016-01-11": 99, "2016-01-12": 99,
          "2016-01-13": 99, "2016-01-14": 99, "2016-01-15": 97.02, "2016-01-19": 97.02, "2016-01-20": 97.02,
          "2016-01-21": 97.02}
# r(Jan 11) = 99/100 - 1 = -1.00% exactly (qualifies, borderline); r(Jan 19) = 97.02/99 - 1 = -2.00%.
NO_MINUTE_FILE = "2016-01-13"         # fails coverage 2, 3, 4 (no signal that day)
NO_EXIT_BAR = "2016-01-19"            # signal day without its 15:59 bar


def _write_root(root, entry=True):
    d = root / "data/history/SPY/sip/all"
    (d / "minute").mkdir(parents=True)
    rows = ["timestamp_utc,timestamp_et,open,high,low,close,volume,trade_count,vwap,session_date"]
    rows += [f"x,x,x,x,x,{c},x,x,x,{s}" for s, c in CLOSES.items()]        # only session_date and close are valid
    (d / "daily.csv").write_text("\n".join(rows) + "\n")
    (d / "manifest.json").write_text("{}")
    for s in ["2016-01-08", "2016-01-11", "2016-01-12", "2016-01-14", "2016-01-15", "2016-01-19", "2016-01-20",
              "2016-01-21", "2016-01-22"]:
        stamps = ["14:59", "15:01", "20:59"] if s != NO_EXIT_BAR else ["14:59", "15:01"]   # 09:59, 10:01, 15:59 ET
        lines = ["timestamp_utc,timestamp_et,open,high,low,close,volume,trade_count,vwap"]
        lines += [f"{s} {t}:00+00:00,x,NOT_A_PRICE,x,x,x,x,x,x" for t in stamps]   # prices must never be parsed
        (d / "minute" / f"{s}.csv").write_text("\n".join(lines) + "\n")
    ca = root / "data/feasibility/execution_20261104T230142Z"
    ca.mkdir(parents=True)
    (ca / "corporate_actions.json").write_text(json.dumps({"corporate_actions": {"cash_dividends": [
        {"symbol": "SPY", "ex_date": "2016-01-08", "rate": "never read"}]}}))
    exp = root / F.EXP
    exp.mkdir(parents=True)
    (exp / "SPEC.md").write_text("synthetic spec\n")
    h = lambda p: hashlib.sha256((root / p).read_bytes()).hexdigest()
    (exp / "SPEC_LOCK.json").write_text(json.dumps({"spec_sha256": h(F.EXP / "SPEC.md"), "data_sha256": {
        str(p): h(p) for p in (F.DAILY, F.MANIFEST, F.DIVIDENDS)}}))
    (root / "research/EXPLORATION_LOG.md").write_text("| x | " + (F.LOG_ENTRY if entry else "other") + " |\n")
    return root


def test_n_required_formula():
    assert F.n_required(None) == 228                                  # ceil(227.09...)
    assert F.n_required(3.0) == 318                                   # DE = 1.4
    assert F.n_required(1.0) == F.n_required(None)


def test_hand_counted_synthetic_calendar(tmp_path, capsys):
    root = _write_root(tmp_path)
    assert F.main([], root=root, period=PERIOD) == 0
    out = next((root / "results/feasibility").glob("prior_day_decline_*")) / "counts.json"
    r = json.loads(out.read_text())
    assert r["sessions"] == {"development": 10, "with_both_prior_closes": 10, "eligible_by_coverage": 8,
                             "failed_condition": {"2 no 09:59 bar": 1, "3 no entry bar 10:01-10:03": 1,
                                                  "4 no exit bar C-1": 2}}
    s = r["signals"]
    assert (s["-0.0100"]["total"], s["-0.0100"]["eligible"], s["-0.0100"]["borderline_within_0.05pp"]) == (2, 1, 1)
    assert (s["-0.0075"]["total"], s["-0.0075"]["eligible"]) == (2, 1)
    assert (s["-0.0150"]["total"], s["-0.0150"]["eligible"]) == (1, 0)
    assert s["-0.0100"]["per_year"] == {"2016": 2}
    assert r["months_primary"] == {"months_with_eligible_signal": 1, "largest_month": 1, "mean_per_signal_month": 1.0}
    assert r["dividends"]["signals_after_stored_ex_date"] == 1
    assert r["dividends"]["quarters_without_stored_ex_date"] == ["2016-03", "2016-06", "2016-09", "2016-12"]
    a = r["rules"]
    assert [a[k]["decision"] for k in ("A2", "A3", "A4", "A5")] == ["abandon", "abandon", "abandon",
                                                                    "deferred: underpowered"]
    assert a["A5"]["n_required"] == 228 and a["A5"]["count"] == 1 and a["A5"]["inputs"]["m"] == 1.0
    text = out.read_text()
    assert "2016-01-11" not in text and "2016-01-19" not in text         # no per-date list of signal sessions
    assert "NOT_A_PRICE" not in text


def test_zero_eligible_signals_reports_shortfall_without_m(tmp_path):
    root = _write_root(tmp_path)
    r = F.count(root, (date(2016, 1, 12), date(2016, 1, 15)))          # no signal in this window
    a5 = r["rules"]["A5"]
    assert a5["count"] == 0 and a5["inputs"]["m"] is None and a5["n_required"] == 228
    assert a5["decision"] == "deferred: underpowered" and "m not calculated" in a5["note"]


@pytest.mark.parametrize("change", ["spec", "data", "log", "second_run"])
def test_refuses_before_counting(tmp_path, change, capsys):
    root = _write_root(tmp_path, entry=change != "log")
    if change == "spec":
        (root / F.EXP / "SPEC.md").write_text("edited\n")
    if change == "data":
        (root / F.DAILY).write_text("session_date,close\n2016-01-07,1\n")
    if change == "second_run":
        (root / "results/feasibility/prior_day_decline_earlier").mkdir(parents=True)
    assert F.main([], root=root, period=PERIOD) == F.EXIT_REFUSED
    assert "REFUSED" in capsys.readouterr().out
    assert len(list((root / "results/feasibility").glob("prior_day_decline_*"))) == (change == "second_run")
