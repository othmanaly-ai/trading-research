"""SYNTHETIC: ops/snapshot_backup.py on temporary databases. No real database or OneDrive folder is touched."""

import importlib.util
import sqlite3
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("snapshot_backup", ROOT / "ops" / "snapshot_backup.py")
sb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sb)


def _project(tmp_path):
    p = tmp_path / "proj"
    (p / "data" / "monitoring").mkdir(parents=True)
    (p / "config").mkdir()
    (p / "config" / "approved_strategies.json").write_text("[]")
    (p / "config" / ".env").write_text("SECRET=never-copied")
    c = sqlite3.connect(p / "data" / "monitoring" / "m_SYNTHETIC.sqlite")
    c.execute("pragma journal_mode=wal")
    c.execute("create table bars(x)")
    c.executemany("insert into bars values (?)", [(i,) for i in range(50)])
    c.commit()
    return p, c                                     # connection left open: a live writer, as in production


def test_consistent_copy_while_open_and_source_untouched(tmp_path):
    p, live = _project(tmp_path)
    src = p / "data" / "monitoring" / "m_SYNTHETIC.sqlite"
    before = src.read_bytes()
    assert sb.run(p, tmp_path / "bk", date(2026, 11, 21), out=lambda s: None) == 0
    copy = tmp_path / "bk" / "2026-11-21" / "data" / "monitoring" / "m_SYNTHETIC.sqlite"
    assert sqlite3.connect(copy).execute("select count(*) from bars").fetchone()[0] == 50
    assert (tmp_path / "bk" / "2026-11-21" / "config" / "approved_strategies.json").exists()
    assert not (tmp_path / "bk" / "2026-11-21" / "config" / ".env").exists()
    assert src.read_bytes() == before
    live.execute("insert into bars values (99)")    # the writer is still free to write
    live.commit()
    live.close()


def test_never_overwrites_and_prunes_only_dated_folders(tmp_path):
    p, live = _project(tmp_path)
    bk = tmp_path / "bk"
    for d in ["2026-11-01", "2026-11-02", "2026-11-03", "notes", "2026-11-04x"]:
        (bk / d).mkdir(parents=True)
    assert sb.run(p, bk, date(2026, 11, 21), keep=2, out=lambda s: None) == 0
    assert sorted(x.name for x in bk.iterdir()) == ["2026-11-03", "2026-11-04x", "2026-11-21", "notes"]
    assert sb.run(p, bk, date(2026, 11, 21), keep=2, out=lambda s: None) == 1     # exists: refused
    live.close()


def test_failure_prunes_nothing(tmp_path):
    p, live = _project(tmp_path)
    live.close()
    (p / "data" / "monitoring" / "m_SYNTHETIC.sqlite").unlink()
    bk = tmp_path / "bk"
    (bk / "2026-11-01").mkdir(parents=True)
    assert sb.run(p, bk, date(2026, 11, 21), keep=0, out=lambda s: None) == 1
    assert (bk / "2026-11-01").exists() and not (bk / "2026-11-21").exists()


def test_unreadable_file_fails_clearly_and_prunes_nothing(tmp_path, monkeypatch):
    """An online-only OneDrive file that cannot be read (seen 2026-11-18) makes the snapshot FAIL, never pass silently."""
    p, live = _project(tmp_path)
    (p / "results").mkdir()
    (p / "results" / "r.json").write_text("{}")
    real = sb.shutil.copytree

    def flaky(src, dst, **kw):
        real(src, dst, **kw)
        if Path(src).name == "results":
            raise sb.shutil.Error([(str(Path(src) / "r.json"), str(Path(dst) / "r.json"), "[WinError 362] provider")])
    monkeypatch.setattr(sb.shutil, "copytree", flaky)
    bk = tmp_path / "bk"
    (bk / "2026-11-01").mkdir(parents=True)
    lines = []
    assert sb.run(p, bk, date(2026, 11, 21), keep=1, out=lines.append) == 1
    assert "could not be read" in lines[-1] and (bk / "2026-11-01").exists() and not (bk / "2026-11-21").exists()
    live.close()
