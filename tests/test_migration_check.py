"""SYNTHETIC: ops/migration_check.py on temporary folders, git repositories and databases. The ".env" files hold
fake placeholder values. Nothing real is read, moved or started."""

import importlib.util
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("migration_check", ROOT / "ops" / "migration_check.py")
mc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mc)
FAKE_SECRET = "FAKE-SYNTHETIC-SECRET-VALUE"


def _tree(root: Path):
    (root / "config").mkdir(parents=True)
    (root / "data" / "jobs").mkdir(parents=True)
    (root / ".venv" / "Lib").mkdir(parents=True)
    (root / ".venv" / "Lib" / "big.py").write_text("recreated, never hashed")
    (root / "config" / "approved_strategies.json").write_text("[]")
    (root / "config" / "intended_paper_account.json").write_text("{}")
    (root / ".env").write_text(f"APCA_API_KEY_ID=FAKEKEY\nAPCA_API_SECRET_KEY={FAKE_SECRET}\n")
    (root / "requirements.lock").write_text("pkg==1.0\n")
    (root / "dashboard" / "web" / "dist").mkdir(parents=True)
    (root / "dashboard" / "web" / "node_modules").mkdir()
    (root / "dashboard" / "web" / "dist" / "index.html").write_text("<html>")
    c = sqlite3.connect(root / "data" / "jobs" / "jobs_SYNTHETIC.sqlite")
    c.execute("create table t(x)")
    c.executemany("insert into t values (?)", [(i,) for i in range(7)])
    c.commit()
    c.close()
    git = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)
    git("init", "-q")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "synthetic")


def test_manifest_withholds_secret_hash_and_skips_recreated(tmp_path):
    _tree(tmp_path / "a")
    out = tmp_path / "m.csv"
    lines = []
    assert mc.manifest(tmp_path / "a", out, out=lines.append) == 0
    text = out.read_text(encoding="utf-8")
    assert "WITHHELD" in text and FAKE_SECRET not in text and "big.py" not in text
    assert mc._sha(tmp_path / "a" / ".env") not in text


def test_manifest_stops_on_unreadable_file(tmp_path, monkeypatch):
    _tree(tmp_path / "a")
    real = mc._sha
    monkeypatch.setattr(mc, "_sha", lambda p: (_ for _ in ()).throw(OSError("provider not running"))
                        if p.name == "approved_strategies.json" else real(p))
    lines = []
    assert mc.manifest(tmp_path / "a", tmp_path / "m.csv", out=lines.append) == 1
    assert any("UNREADABLE" in x for x in lines) and lines[-1].startswith("STOP")


def test_cloud_only_files_stop_the_move(tmp_path, monkeypatch):
    _tree(tmp_path / "a")
    monkeypatch.setattr(mc, "_cloud_only", lambda p: p.name == "approved_strategies.json")
    lines = []
    assert mc.placeholders(tmp_path / "a", out=lines.append) == 1 and lines[-1].startswith("STOP")
    assert mc.manifest(tmp_path / "a", tmp_path / "m.csv", out=lines.append) == 1     # never hashed (no hydration)


def test_compare_reports_every_difference(tmp_path):
    _tree(tmp_path / "a")
    shutil.copytree(tmp_path / "a", tmp_path / "b")
    mc.manifest(tmp_path / "a", tmp_path / "a.csv", out=lambda s: None)
    mc.manifest(tmp_path / "b", tmp_path / "b.csv", out=lambda s: None)
    assert mc.compare(tmp_path / "a.csv", tmp_path / "b.csv", out=lambda s: None) == 0
    (tmp_path / "b" / "requirements.lock").unlink()                   # the 2026-11-18 scratch-run defect
    mc.manifest(tmp_path / "b", tmp_path / "b.csv", out=lambda s: None)
    lines = []
    assert mc.compare(tmp_path / "a.csv", tmp_path / "b.csv", out=lines.append) == 1
    assert any("MISSING requirements.lock" in x for x in lines)


def _verify(tmp_path, **kw):
    old, new, snap = tmp_path / "old", tmp_path / "new", tmp_path / "snap"
    rd = tmp_path / "local" / "TradingProject" / "operations"
    rd.mkdir(parents=True)
    (rd / "operations.sqlite").write_text("")
    lines = []
    defaults = dict(out=lines.append, pip_freeze=lambda: "pkg==1.0\n", fingerprint_fn=lambda: mc.FINGERPRINT,
                    runtime_fn=lambda: rd, virt_fn=lambda: None, prefix=new / ".venv")
    defaults.update(kw)
    return mc.verify(old, new, snap, **defaults), lines


@pytest.fixture
def copies(tmp_path, monkeypatch):
    _tree(tmp_path / "old")
    shutil.copytree(tmp_path / "old", tmp_path / "new")
    (tmp_path / "snap" / "data" / "jobs").mkdir(parents=True)
    shutil.copy(tmp_path / "old" / "data" / "jobs" / "jobs_SYNTHETIC.sqlite", tmp_path / "snap" / "data" / "jobs")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(mc.sys, "version", "3.15.2 (synthetic)")
    return tmp_path


def test_verify_passes_on_an_exact_copy_and_never_prints_the_secret(copies):
    code, lines = _verify(copies)
    out = "\n".join(lines)
    assert code == 0, out
    assert FAKE_SECRET not in out and "FAKEKEY" not in out


@pytest.mark.parametrize("breakage,expect", [
    (lambda t: (t / "new" / ".env").write_text("APCA_API_KEY_ID=\n"), ".env present"),
    (lambda t: (t / "new" / "config" / "paper_order_test_authorization.json").write_text("{}"), "absent (orders"),
    (lambda t: sqlite3.connect(t / "new" / "data" / "jobs" / "jobs_SYNTHETIC.sqlite").execute(
        "insert into t values (99)").connection.commit(), "database"),
    (lambda t: (t / "new" / "dashboard" / "web" / "dist" / "index.html").unlink(), "frontend build"),
])
def test_verify_fails_on_each_breakage(copies, breakage, expect):
    breakage(copies)
    code, lines = _verify(copies)
    assert code == 1 and any(x.strip().startswith("FAIL") and expect in x for x in lines), lines


def test_verify_fails_on_upgrades_fingerprint_and_wrong_records(copies, tmp_path):
    code, lines = _verify(copies, pip_freeze=lambda: "pkg==1.1\n", fingerprint_fn=lambda: "0000000000000000",
                          runtime_fn=lambda: tmp_path / "elsewhere", virt_fn=lambda: "inside a packaged app")
    fails = [x for x in lines if x.strip().startswith("FAIL")]
    assert code == 1 and len(fails) == 4, fails
