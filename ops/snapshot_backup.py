"""Consistent snapshot of the project's databases and small irreplaceable folders (proposal O3, section 6).

    .venv\\Scripts\\python.exe ops\\snapshot_backup.py --dest "%USERPROFILE%\\OneDrive\\Backups\\TradingProject" [--keep 14]

Why: OneDrive must never sync a database that is being written (monitor.sqlite is written every minute). This copies
each data\\**\\*.sqlite with SQLite's own backup API from a READ-ONLY connection (a consistent copy even while the
worker writes; the live file is never locked for writing or modified), checks each copy with `pragma integrity_check`,
and copies config\\ and results\\. Only the finished, closed copies land in the destination, so OneDrive syncs only
those.

Safety:
- the source is opened read-only (mode=ro); nothing in the project or in %LOCALAPPDATA% is changed;
- a snapshot is written to <dest>\\<yyyy-mm-dd>.partial and renamed to <dest>\\<yyyy-mm-dd> only if every database
  says `ok`; an existing folder for the date is never overwritten (exit 1);
- old snapshots are pruned only when this snapshot is complete, only folders named exactly yyyy-mm-dd, and the newest
  `keep` are always kept;
- `.env` (credentials) is never copied; keys can be re-issued instead.
Manual command; scheduling it is a separate owner decision. Exit 0 ok, 1 failed (nothing pruned).
"""

import argparse
import re
import shutil
import sqlite3
import sys
from datetime import date
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
FOLDERS = ("config", "results")
DATED = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def snapshot_db(src: Path, dst: Path) -> dict:
    dst.parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
        check = d.execute("pragma integrity_check").fetchone()[0]
        tables = [r[0] for r in d.execute("select name from sqlite_master where type='table' order by name")]
        rows = {t: d.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tables}
    finally:
        d.close()
        s.close()
    return {"db": str(src), "integrity": check, "rows": rows}


def run(project: Path, dest: Path, today: date, keep: int = 14, out=print, folders=FOLDERS) -> int:
    final = dest / today.isoformat()
    if final.exists():
        out(f"FAILED: {final} already exists; nothing overwritten")
        return 1
    part = dest / (today.isoformat() + ".partial")
    if part.exists():
        shutil.rmtree(part)                    # an earlier interrupted attempt of this same tool, never a snapshot
    results = []
    for src in sorted((project / "data").glob("**/*.sqlite")):
        results.append(snapshot_db(src, part / src.relative_to(project)))
        out(f"  {results[-1]['integrity']:<4} {src.relative_to(project)}  rows {sum(results[-1]['rows'].values())}")
    unreadable = []
    for f in folders:
        if (project / f).is_dir():
            try:
                shutil.copytree(project / f, part / f, ignore=shutil.ignore_patterns(".env", "*.sqlite*"))
            except shutil.Error as exc:            # e.g. an online-only OneDrive file while OneDrive is not running
                unreadable += [e[0] for e in exc.args[0]]
    bad = [r for r in results if r["integrity"] != "ok"]
    if bad or not results or unreadable:
        why = ("no database found" if not results else f"integrity not ok: {[r['db'] for r in bad]}" if bad
               else f"{len(unreadable)} file(s) could not be read, first: {unreadable[0]}")
        out(f"FAILED: {why}; kept as {part}; nothing pruned")
        return 1
    part.rename(final)
    out(f"OK: {len(results)} database(s) ok -> {final}")
    old = sorted(p for p in dest.iterdir() if p.is_dir() and DATED.match(p.name))
    for p in old[:-keep] if keep > 0 else []:
        shutil.rmtree(p)
        out(f"  pruned {p.name}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dest", required=True, type=Path)
    ap.add_argument("--keep", type=int, default=14)
    ap.add_argument("--project", type=Path, default=PROJECT)
    ap.add_argument("--folders", default=",".join(FOLDERS), help="folders copied besides the databases ('' for none)")
    a = ap.parse_args(argv)
    a.dest.mkdir(parents=True, exist_ok=True)
    return run(a.project, a.dest, date.today(), a.keep, folders=[f for f in a.folders.split(",") if f])


if __name__ == "__main__":
    sys.exit(main())
