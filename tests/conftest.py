"""Test isolation: no test may read or write the real review ledger, owner authorization file or
monitoring database, launch a real monitoring worker process, or see a real API key."""

import pytest


@pytest.fixture(autouse=True)
def _isolate_reviewer(tmp_path, monkeypatch):
    from trading.reviewer import budget
    monkeypatch.setattr(budget, "DB_PATH", tmp_path / "reviews" / "reviews.sqlite")
    monkeypatch.setattr(budget, "AUTH_PATH", tmp_path / "MODEL_REVIEW_AUTHORIZATION.json")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def _isolate_monitor(tmp_path, monkeypatch):
    from trading.monitor import control
    from trading.monitor import store as mst
    mdir = tmp_path / "monitoring"
    monkeypatch.setattr(mst, "MONITOR_DIR", mdir)
    monkeypatch.setattr(mst, "DB_PATH", mdir / "monitor.sqlite")
    monkeypatch.setattr(mst, "LOCK_PATH", mdir / "worker.lock")
    monkeypatch.setattr(mst, "LOG_PATH", mdir / "worker.log")
    launched = []

    def fake_spawn(cmd, cwd, env, log_path):            # never starts a real process in tests
        launched.append(cmd)
        return 40000 + len(launched)
    monkeypatch.setattr(control, "SPAWN", fake_spawn)
    yield launched
    # A test server's supervisor thread re-reads DB_PATH on every loop step. If it were still mid-step when the paths
    # above are restored, its next step would use the REAL monitoring database (seen 2026-11-18: a synthetic copy's
    # database received a heartbeat_stale incident when the suite ended). Wait for every supervisor to stop first.
    import threading
    for t in [t for t in threading.enumerate() if t.name == "monitor-supervisor"]:
        t.join(timeout=60)
        assert not t.is_alive(), "a monitor supervisor thread did not stop; set its stop event before teardown"
