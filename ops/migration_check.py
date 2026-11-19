"""Checks for the approved move to C:\\TradingProject (docs/MIGRATION_RUNBOOK_2026-11-21.md). Read-only: it never
starts, stops, moves or changes anything, never contacts the broker, and never prints a secret.

    python ops\\migration_check.py placeholders --root <folder>              exit 1 if any cloud-only file remains
    python ops\\migration_check.py manifest --root <folder> --out <csv>      exit 1 if any file cannot be read
    python ops\\migration_check.py compare <old.csv> <new.csv>               exit 1 on any difference
    python ops\\migration_check.py verify --old <folder> --new <folder> --snapshot <folder>
        run with the NEW folder's interpreter, from the NEW folder; exit 0 only if every check passes

Nothing is skipped silently: an unreadable or cloud-only file is an error that stops the move.
"""

import argparse
import csv
import hashlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

RECREATED = {".venv", "node_modules", "__pycache__", ".pytest_cache"}     # rebuilt, never copied
CLOUD_ONLY = 0x400000 | 0x40000 | 0x1000      # RECALL_ON_DATA_ACCESS, RECALL_ON_OPEN, OFFLINE
SECRET_NAMES = {".env"}                       # hashed for comparison, but the hash is never written or printed
FINGERPRINT = "6cc6999855edd4f1"
REQUIRED_ENV_KEYS = ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")
REQUIRED_CONFIG = ("config/approved_strategies.json", "config/intended_paper_account.json")
MUST_NOT_EXIST = ("config/paper_order_test_authorization.json",)


def _files(root: Path):
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in RECREATED)
        for f in sorted(files):
            yield Path(d) / f


def _cloud_only(p: Path) -> bool:
    return bool(getattr(os.stat(p, follow_symlinks=False), "st_file_attributes", 0) & CLOUD_ONLY)


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def placeholders(root: Path, out=print) -> int:
    found = [p for p in _files(root) if _cloud_only(p)]
    by_top: dict[str, int] = {}
    for p in found:
        top = p.relative_to(root).parts[0]
        by_top[top] = by_top.get(top, 0) + 1
    out(f"cloud-only files: {len(found)}" + (f" ({', '.join(f'{k} {v}' for k, v in sorted(by_top.items()))})" if found else ""))
    for p in found[:20]:
        out(f"  {p.relative_to(root)}")
    out("PASS: every file is on this device" if not found else "STOP: download these first (do not migrate)")
    return 1 if found else 0


def manifest(root: Path, out_csv: Path, out=print) -> int:
    rows, errors = [], []
    for p in _files(root):
        rel = str(p.relative_to(root))
        try:
            if _cloud_only(p):
                raise OSError("cloud-only (not downloaded)")
            digest = _sha(p)
            rows.append({"rel": rel, "bytes": p.stat().st_size,
                         "sha256": "WITHHELD (secret)" if p.name in SECRET_NAMES else digest})
        except OSError as exc:
            errors.append(f"{rel}: {exc}")
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["rel", "bytes", "sha256"])
        w.writeheader()
        w.writerows(rows)
    out(f"files hashed: {len(rows)}; unreadable: {len(errors)} -> {out_csv}")
    for e in errors[:20]:
        out(f"  UNREADABLE {e}")
    out("PASS: every file read" if not errors else "STOP: unreadable files (do not migrate)")
    return 1 if errors else 0


def compare(old_csv: Path, new_csv: Path, out=print) -> int:
    load = lambda f: {r["rel"]: (r["bytes"], r["sha256"]) for r in csv.DictReader(open(f, encoding="utf-8"))}
    a, b = load(old_csv), load(new_csv)
    missing = sorted(set(a) - set(b))
    extra = sorted(set(b) - set(a))
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
    out(f"old {len(a)} files, new {len(b)} files; missing {len(missing)}, extra {len(extra)}, different {len(changed)}")
    for tag, items in (("MISSING", missing), ("EXTRA", extra), ("DIFFERENT", changed)):
        for k in items[:20]:
            out(f"  {tag} {k}")
    ok = not (missing or extra or changed)
    out("PASS: identical file sets (secrets compared in verify)" if ok else "STOP: the copy differs")
    return 0 if ok else 1


# ------------------------------------------------------------------------------------------------ verify
def _git(root: Path, *args) -> tuple[int, str]:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def _env_keys(p: Path) -> dict[str, bool]:
    present = {k: False for k in REQUIRED_ENV_KEYS}
    if p.is_file():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            k, sep, v = line.partition("=")
            if sep and k.strip() in present and v.strip().strip('"').strip("'"):
                present[k.strip()] = True
    return present


def _db_rows(p: Path) -> tuple[str, dict]:
    c = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        check = c.execute("pragma integrity_check").fetchone()[0]
        tables = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
        return check, {t: c.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tables}
    finally:
        c.close()


def verify(old: Path, new: Path, snapshot: Path, out=print, *, pip_freeze=None, fingerprint_fn=None,
           runtime_fn=None, virt_fn=None, prefix=None) -> int:
    results: list[tuple[str, bool, str]] = []
    add = lambda name, ok, detail: results.append((name, bool(ok), detail))

    # interpreter and dependencies
    pre = Path(prefix or sys.prefix)
    add("interpreter is the new folder's .venv", pre.resolve() == (new / ".venv").resolve(), f"{sys.executable}")
    add("Python version 3.15.2", sys.version.split()[0] == "3.15.2", sys.version.split()[0])
    freeze = pip_freeze() if pip_freeze else subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True,
                                                            text=True).stdout
    lock = (new / "requirements.lock").read_text(encoding="utf-8")
    norm = lambda s: sorted(x.strip() for x in s.splitlines() if x.strip() and not x.startswith("#"))
    diff = sorted(set(norm(freeze)) ^ set(norm(lock)))
    add("pip freeze equals requirements.lock (no upgrades)", not diff, "identical" if not diff else f"differs: {diff[:6]}")

    # git
    for what, args in (("HEAD", ("rev-parse", "HEAD")), ("branch", ("rev-parse", "--abbrev-ref", "HEAD")),
                       ("status", ("status", "--porcelain"))):
        (ro, so), (rn, sn) = _git(old, *args), _git(new, *args)
        add(f"git {what} equal", ro == rn == 0 and so == sn, so.splitlines()[0][:60] if so and what != "status"
            else f"{len(sn.splitlines())} changed/untracked entries in both" if so == sn else "DIFFERENT")
    rc, _ = _git(new, "fsck", "--full", "--no-dangling", "--no-progress")
    add("git fsck (new)", rc == 0, f"exit {rc}")

    # ignored configuration (never printed)
    env_old, env_new = old / ".env", new / ".env"
    keys = _env_keys(env_new)
    add(".env present with both key names set (values not shown)", all(keys.values()),
        ", ".join(f"{k} {'set' if v else 'MISSING'}" for k, v in keys.items()))
    add(".env identical to the old folder's (compared, not shown)", env_old.is_file() and env_new.is_file()
        and _sha(env_old) == _sha(env_new), "identical" if env_new.is_file() else "missing")
    for rel in REQUIRED_CONFIG:
        a, b = old / rel, new / rel
        add(f"{rel} copied", b.is_file() and a.is_file() and _sha(a) == _sha(b), "identical" if b.is_file() else "missing")
    for rel in MUST_NOT_EXIST:
        add(f"{rel} absent (orders stay unauthorized)", not (new / rel).exists(), "absent" if not (new / rel).exists()
            else "PRESENT")

    # databases against the verified snapshot
    snap = {str(p.relative_to(snapshot)): p for p in snapshot.glob("data/**/*.sqlite")}
    here = {str(p.relative_to(new)): p for p in new.glob("data/**/*.sqlite")}
    add("same database files as the snapshot", set(snap) == set(here) and snap, f"{len(here)} of {len(snap)}")
    for rel in sorted(set(snap) & set(here)):
        (cn, rn_), (cs, rs) = _db_rows(here[rel]), _db_rows(snap[rel])
        add(f"database {rel}", cn == "ok" and rn_ == rs, f"integrity {cn}; {sum(rn_.values())} rows; "
            + ("equal to snapshot" if rn_ == rs else "ROW COUNTS DIFFER"))

    # authoritative records stay where they are
    if runtime_fn is None or virt_fn is None:
        from trading.operations import paths
        runtime_fn, virt_fn = runtime_fn or paths.runtime_dir, virt_fn or paths.virtualization_problem
    rd = Path(runtime_fn())
    expected = Path(os.environ.get("LOCALAPPDATA", "")) / "TradingProject" / "operations"
    add("operations records path unchanged", rd == expected and (rd / "operations.sqlite").is_file(), str(rd))
    problem = virt_fn()
    add("not inside a packaged app", problem is None, "normal process" if problem is None else problem[:80])

    # code identity
    if fingerprint_fn is None:
        import trading
        from trading.operations.runner import code_fingerprint as fingerprint_fn
        add("code loaded from the new folder", Path(trading.__file__).resolve().is_relative_to(new.resolve()),
            str(Path(trading.__file__).parent))
    fp = fingerprint_fn()
    add(f"fingerprint {FINGERPRINT}", fp == FINGERPRINT, fp)

    # frontend build
    idx = new / "dashboard" / "web" / "dist" / "index.html"
    add("frontend build present", idx.is_file() and (new / "dashboard" / "web" / "node_modules").is_dir(),
        str(idx) if idx.is_file() else "missing")

    for name, ok, detail in results:
        out(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}")
    bad = [r for r in results if not r[1]]
    out(f"{len(results) - len(bad)} of {len(results)} checks passed" + ("" if not bad else ": STOP, roll back"))
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("placeholders")
    p.add_argument("--root", type=Path, required=True)
    m = sub.add_parser("manifest")
    m.add_argument("--root", type=Path, required=True)
    m.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("compare")
    c.add_argument("old", type=Path)
    c.add_argument("new", type=Path)
    v = sub.add_parser("verify")
    for k in ("--old", "--new", "--snapshot"):
        v.add_argument(k, type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "placeholders":
        return placeholders(a.root)
    if a.cmd == "manifest":
        return manifest(a.root, a.out)
    if a.cmd == "compare":
        return compare(a.old, a.new)
    sys.path.insert(0, str(a.new.resolve()))      # import the NEW folder's code (this file lives in ops/)
    return verify(a.old, a.new, a.snapshot)


if __name__ == "__main__":
    sys.exit(main())
