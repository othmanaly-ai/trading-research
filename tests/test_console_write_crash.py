"""SYNTHETIC regression test for the 2026-11-27 dry-run stop, where writing to the console failed at the first
decision minute (09:30 ET). Fake clock, fake broker, fake monitoring data; no network, no keys, no orders.

Before the fix, the console write raised inside the session loop and again inside the crash handler, so the run was
never closed and no report was written. Console output is now best-effort: recording continues, and a genuine runner
failure is still recorded as a crash."""

import pytest

from trading.operations import report, runner
from trading.operations import schedule as sc
from tests.test_operations_runner import EARLY, FakeBroker, FakeClock, env, et  # noqa: F401  (env is a fixture)
from trading.operations.store import OpsStore


class BrokenConsole:
    """Console output that fails from 09:30 ET on and stays broken (as a lost console does)."""

    def __init__(self, clk):
        self.clk, self.calls = clk, 0

    def __call__(self, msg):
        if self.clk.now() >= et(EARLY, "09:30:00"):
            self.calls += 1
            raise OSError(22, "SYNTHETIC console write failure")


@pytest.fixture
def store(env):
    tmp, _ = env
    s = OpsStore(tmp / "ops" / "operations.sqlite")
    yield s
    s.close()


def _runner(tmp_path, store, on_tick=None):
    plan = sc.plan_for(EARLY)
    clk = FakeClock(et(EARLY, "09:09:24"))
    console = BrokenConsole(clk)
    r = runner.Runner(store, client_factory=lambda: FakeBroker(clk, plan), now_fn=clk.now, sleep=clk.sleep,
                      mono=clk.mono, reports_dir=tmp_path / "reports", echo=console, on_tick=on_tick)
    return r, clk, console


def test_broken_console_at_0930_keeps_recording_and_saves_the_report(env, store):
    tmp, _ = env
    r, clk, console = _runner(tmp, store)
    assert r.run() == 0
    assert console.calls > 0                                   # the console really was broken
    assert len(store.decisions_for(str(EARLY))) == 205
    rep = report.classify(store, EARLY, clk.now())
    assert rep["classification"] == "PASS", rep["reasons"]
    assert rep["decisions"]["recorded"] == 205 and rep["decisions"]["missing"] == 0
    assert store.latest_report(str(EARLY))["classification"] == "PASS"
    assert (tmp / "reports" / f"{EARLY}.json").exists()
    assert store.runs_for(str(EARLY))[0]["exit_reason"] == "completed"


def test_genuine_failure_with_broken_console_is_still_recorded_as_a_crash(env, store):
    tmp, _ = env
    clk_box = {}

    def tick():
        if clk_box["clk"].now() >= et(EARLY, "09:45:00"):
            raise RuntimeError("SYNTHETIC runner failure")

    r, clk, _ = _runner(tmp, store, on_tick=tick)
    clk_box["clk"] = clk
    assert r.run() == 1
    run = store.runs_for(str(EARLY))[0]
    assert run["ended_utc"] is not None and run["exit_reason"] == "crash: RuntimeError"
