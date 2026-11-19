"""SYNTHETIC: the guarded scheduled start (proposal O2). Fake clocks, fake start-up, temporary log folders.
Nothing here starts a process, registers a task or reads real records; none of it is evidence."""

import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import pytest

from trading import startup

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
# 2026-11-19 (Thursday, regular session): 09:25 ET = 14:25 UTC. 2026-11-27 (day after Thanksgiving): early close 13:00
# ET, same open. 2026-11-21 Saturday; 2026-11-26 Thanksgiving (closed).
CASES = [
    (datetime(2026, 11, 19, 13, 30, tzinfo=UTC), True),    # 08:30 ET trigger
    (datetime(2026, 11, 19, 14, 5, tzinfo=UTC), True),     # 09:05 ET retry
    (datetime(2026, 11, 19, 14, 24, 59, tzinfo=UTC), True),
    (datetime(2026, 11, 19, 14, 25, tzinfo=UTC), False),   # final pre-open check: no launches from here on
    (datetime(2026, 11, 19, 15, 0, tzinfo=UTC), False),    # late, in session
    (datetime(2026, 11, 19, 21, 5, tzinfo=UTC), False),    # 16:05 ET, between the close and the report
    (datetime(2026, 11, 19, 23, 0, tzinfo=UTC), False),    # evening catch-up
    (datetime(2026, 11, 27, 19, 0, tzinfo=UTC), False),    # 14:00 ET after an early close
    (datetime(2026, 11, 27, 13, 30, tzinfo=UTC), True),    # early-close day, morning
    (datetime(2026, 11, 21, 15, 0, tzinfo=UTC), True),     # Saturday: no session, runner never started
    (datetime(2026, 11, 26, 15, 0, tzinfo=UTC), True),     # Thanksgiving: no session
]


@pytest.mark.parametrize("now,allowed", CASES)
def test_start_window(now, allowed):
    ok, why = startup.scheduled_start_allowed(now)
    assert ok is allowed, why


def _go(tmp_path, now, rc=0, virt=None):
    calls, opened = [], []

    def fake_run(port, *, check_only):
        calls.append(check_only)
        print("  OK    fake start-up step")
        return rc

    code = startup.scheduled(now_fn=lambda: now, run_fn=fake_run, open_fn=opened.append, log_dir=tmp_path,
                             virt_fn=lambda: virt)
    return code, calls, opened


def test_morning_ready_starts_and_logs_without_opening(tmp_path):
    code, calls, opened = _go(tmp_path, datetime(2026, 11, 19, 13, 30, tzinfo=UTC))
    assert (code, calls, opened) == (0, [False], [])
    text = (tmp_path / "startup_2026-11-19.log").read_text(encoding="utf-8")
    assert "start allowed" in text and "fake start-up step" in text and "exit code 0 (READY)" in text


def test_not_ready_is_logged_and_opened(tmp_path):
    code, calls, opened = _go(tmp_path, datetime(2026, 11, 19, 14, 5, tzinfo=UTC), rc=1)
    assert (code, calls) == (1, [False])
    assert opened == [tmp_path / "startup_2026-11-19.log"]
    assert "exit code 1 (NOT READY)" in opened[0].read_text(encoding="utf-8")


def test_after_close_catch_up_is_check_only_and_never_launches(tmp_path):
    code, calls, opened = _go(tmp_path, datetime(2026, 11, 19, 23, 0, tzinfo=UTC), rc=0)
    assert code == startup.OUTSIDE_WINDOW and calls == [True]      # check_only=True: run() launches nothing
    assert opened and "CHECK ONLY" in opened[0].read_text(encoding="utf-8")


def test_check_only_run_never_launches(monkeypatch, capsys):
    """The check-only path of the existing start-up never calls launch, whatever is missing."""
    monkeypatch.delenv("ORDER_SUBMISSION_ENABLED", raising=False)
    monkeypatch.setenv("TRADING_MODE", "paper")
    launched = []
    code = startup.run(check_only=True, probe_server=lambda p: None, launch=lambda a: launched.append(a) or 1,
                       readiness_fn=lambda p: None, sleep=lambda s: None, venv_ok=True,
                       runner_check_fn=lambda t: {"status": "FAIL", "summary": "no dry-run runner is running", "detail": {}},
                       now_fn=lambda: datetime(2026, 11, 19, 23, 0, tzinfo=UTC))
    assert launched == [] and code == 1


def test_two_triggers_append_to_one_daily_log(tmp_path):
    _go(tmp_path, datetime(2026, 11, 19, 13, 30, tzinfo=UTC))
    _go(tmp_path, datetime(2026, 11, 19, 14, 5, tzinfo=UTC))
    assert (tmp_path / "startup_2026-11-19.log").read_text(encoding="utf-8").count("SCHEDULED START") == 2


def test_packaged_app_is_refused_before_anything(tmp_path):
    code, calls, opened = _go(tmp_path, datetime(2026, 11, 19, 13, 30, tzinfo=UTC), virt="inside a packaged app")
    assert (code, calls, opened) == (startup.REFUSED, [], []) and not list(tmp_path.iterdir())


def test_open_failure_does_not_hide_the_result(tmp_path):
    def broken(_):
        raise OSError("no desktop")
    code = startup.scheduled(now_fn=lambda: datetime(2026, 11, 19, 14, 5, tzinfo=UTC),
                             run_fn=lambda port, check_only: 1, open_fn=broken, log_dir=tmp_path, virt_fn=lambda: None)
    assert code == 1


def test_cli_rejects_scheduled_with_check_only():
    with pytest.raises(SystemExit):
        startup.main(["--scheduled", "--check-only"])


def test_task_definition_matches_the_proposal():
    """ops/morning_startup.xml (NOT registered) has exactly the reviewed settings."""
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    root = ET.parse(ROOT / "ops" / "morning_startup.xml").getroot()
    trig = root.findall("t:Triggers/t:CalendarTrigger", ns)
    assert [t.find("t:StartBoundary", ns).text[11:] for t in trig] == ["08:30:00", "09:05:00"]
    for t in trig:
        days = {d.tag.split("}")[1] for d in t.find("t:ScheduleByWeek/t:DaysOfWeek", ns)}
        assert days == {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
    s = root.find("t:Settings", ns)
    want = {"MultipleInstancesPolicy": "IgnoreNew", "StartWhenAvailable": "false", "WakeToRun": "false",
            "ExecutionTimeLimit": "PT20M", "RunOnlyIfNetworkAvailable": "false"}
    assert {k: s.find(f"t:{k}", ns).text for k in want} == want
    p = root.find("t:Principals/t:Principal", ns)
    assert p.find("t:LogonType", ns).text == "InteractiveToken" and p.find("t:RunLevel", ns).text == "LeastPrivilege"
    ex = root.find("t:Actions/t:Exec", ns)
    assert ex.find("t:Command", ns).text == r"C:\TradingProject\.venv\Scripts\python.exe"
    assert ex.find("t:Arguments", ns).text == "-m trading.startup --scheduled"
    assert ex.find("t:WorkingDirectory", ns).text == r"C:\TradingProject"
    assert root.find("t:Actions", ns).get("Context") == "Author" and len(root.findall("t:Actions/t:Exec", ns)) == 1


@pytest.mark.parametrize("at,code", [("2026-11-23T08:30:00-05:00", 0), ("2026-11-23T09:25:00-05:00", 3),
                                     ("2026-11-23T16:05:00-05:00", 3), ("2026-11-21T10:00:00-05:00", 0)])
def test_window_check_flag_decides_and_starts_nothing(at, code, monkeypatch, capsys):
    monkeypatch.setattr(startup, "run", lambda *a, **k: pytest.fail("window check must not run the start-up"))
    monkeypatch.setattr(startup, "scheduled", lambda *a, **k: pytest.fail("window check must not run the start-up"))
    assert startup.main(["--window-check-at", at]) == code
    assert "nothing started" in capsys.readouterr().out


def test_window_check_needs_an_offset():
    with pytest.raises(SystemExit):
        startup.main(["--window-check-at", "2026-11-23T10:00:00"])
