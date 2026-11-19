# Reliable morning start-up and the OneDrive move: PROPOSAL (nothing installed, nothing moved)

Written 2026-11-17; completed 2026-11-18 with the exact task definition, the move runbook, verification, rollback and
backup; implementation package added 2026-11-18 evening (sections 9-10). **Status: proposed only.** No scheduled task
exists, no power setting was changed, no file was moved, no service was restarted. Two owner decisions: **O2**
(scheduled start, section 3) and **O3** (move out of OneDrive, sections 4-6). **Section 10 is the single approval
request.** Neither changes the dry-run code, its acceptance rules or the fingerprint `6cc6999855edd4f1`.

Package files (all in git, none installed):
- `ops/morning_startup.xml`: the task definition;
- `trading/startup.py --scheduled`: the guarded scheduled entry, with its tests in `tests/test_scheduled_startup.py`;
- `ops/snapshot_backup.py`: the database snapshot, with its tests in `tests/test_snapshot_backup.py`;
- `docs/RECOVERY_GUIDE.md`: the recovery guide.

## 1. Evidence

**Missed pre-open checks** (`python -m trading.operations acceptance`, owner, normal PowerShell):

| Session | First run | Result |
|---|---|---|
| 2026-11-12 | 09:30:21 ET | INCOMPLETE: I2 late start, I3 no final pre-open check |
| 2026-11-16 | 12:14:23 ET | INCOMPLETE: I2, I3, N1 306 of 385 decision minutes missing |
| 2026-11-17 | 09:34:04 ET | INCOMPLETE: I2, I3, N1 4 of 385 decision minutes missing |
| 2026-11-11, 11-13, 11-18 | before 09:25 ET | PASS (streak after 11-18: 1 of 5) |

The runner worked each day; only the start was late.

**OneDrive interruptions:** online-only `.venv` files (11-15, python would not start); 2,727 online-only
`node_modules` files (11-17, page build failed; downloaded 11-18); the `.git` reflog (11-17, commit refused). Measured
2026-11-18: still online-only: `data` 1,629 files (history), `graphify-out` 247, `results` 12, `dashboard` 8, `.git` 1.
`monitor.sqlite` (16.3 MB, plus a 3.9 MB write-ahead log) is written every minute while OneDrive syncs it.

**This PC (read-only checks, 2026-11-18):**
- power plan "Ultimate Performance (ExitLag)": on mains, sleep never and hibernate never;
- wake timers disabled;
- time zone Eastern Standard Time;
- 84 GB free on C:;
- Python 3.15.2 at `C:\Users\othma\AppData\Local\Python\pythoncore-3.15-64`.

The last outages came from the PC being powered off (18:47 ET on 11-18), not from sleep.

## 2. What already holds (no change needed)

- `python -m trading.startup` reuses healthy processes, never kills or restarts. It starts the server and the runner
  in their own windows, waits at most about 5 minutes in total (60 + 90 + 120 s), then exits READY (0) or NOT READY (1).
- Duplicate protection: the server refuses a second server on 8765; the worker and the runner hold OS locks.
- Dry-run records live in `%LOCALAPPDATA%\TradingProject\operations` (outside OneDrive; not moved by O3).

## 3. O2: one scheduled task, two morning triggers

**The task:** one task, `\TradingProject\Morning startup`, that runs the same command you run by hand. A single task
with two triggers (not two tasks) guarantees, with "do not start a new instance", that two starts can never run at
once.

**Exact definition (NOT registered): `ops/morning_startup.xml`**, checked by `tests/test_scheduled_startup.py`.

| Field | Value |
|---|---|
| Name | `\TradingProject\Morning startup` |
| Account | `OTHMAN\othma`, the account that registers it; **only while that account is logged on** (`InteractiveToken`); no stored password; **no administrator rights** (`LeastPrivilege`) |
| Triggers | Monday-Friday 08:30 and 09:05 local time (Eastern), from 2026-11-23 |
| Interpreter | `C:\TradingProject\.venv\Scripts\python.exe` (the recreated project environment; startup step 1 fails if it is any other) |
| Arguments | `-m trading.startup --scheduled` |
| Working directory | `C:\TradingProject` |
| Settings | do not start a new instance (`IgnoreNew`); no catch-up (`StartWhenAvailable` false); never wakes the PC; runs on battery; no network condition; stopped after 20 minutes |

**What `--scheduled` adds to the existing start-up** (the same `trading.startup.run`, so the same reuse-only, never-kill
behaviour and single-instance locks):
1. **Start window.** On a session day it may launch only before the final pre-open check (09:25 ET). At or after
   09:25 it runs **check only** and exits 3, so a delayed or manual "Run" can never add a run to a session date. On a
   non-session day it may start the server only; the runner is never started there, because it is not required.
2. **Refusal inside a packaged app** (exit 2), the same check the operations commands use.
3. **A log** that both triggers append to: `%LOCALAPPDATA%\TradingProject\startup\startup_<ET date>.log`.
4. **Visible failure:** on any non-zero exit the log opens in Notepad on your desktop.

Exit codes, as shown in Task Scheduler's "Last Run Result": 0 READY, 1 NOT READY, 2 refused, 3 outside the start
window.

**Install, check, remove (normal PowerShell; NOT run):**

```powershell
Register-ScheduledTask -TaskPath "\TradingProject\" -TaskName "Morning startup" -Xml (Get-Content -Raw C:\TradingProject\ops\morning_startup.xml)
Get-ScheduledTask -TaskPath "\TradingProject\" | Get-ScheduledTaskInfo
Unregister-ScheduledTask -TaskPath "\TradingProject\" -TaskName "Morning startup" -Confirm:$false
```

**What each setting does, and what happens when things go wrong:**

| Situation | Behaviour | Why this choice |
|---|---|---|
| Logged in, PC on at 08:30 | runs; startup ends READY or NOT READY in a visible window | the normal case |
| 09:05 trigger after a good 08:30 | runs; finds the server, worker and runner healthy; reports READY; starts nothing | the retry costs nothing |
| 08:30 failed (for example network down) | 09:05 tries again before the 09:25 final check | one retry, no loop |
| Both still running (a hang) | the second start is ignored (`IgnoreNew`) | never two starts at once |
| PC asleep at the trigger | does not run, and does not wake the PC (`WakeToRun` false; wake timers are off) | on mains this plan never sleeps |
| PC off or you are logged out at both triggers | **missed; no catch-up later** (`StartWhenAvailable` false) | see below |
| Startup hangs | ended after 20 minutes; it normally exits within about 5 | never a long-running hidden task |
| On battery | runs anyway | a laptop on battery still needs the start |
| Logged in at 10:00 after both triggers passed | nothing runs (no catch-up); the session is late or missed, visibly | a late start is your manual choice |
| Someone presses "Run" after 09:25 on a session day, including after the close | check only, exit 3; **nothing is launched** | the guard, tested at 09:25:00, in session, at 16:05 (between the close and the report), in the evening, and after an early close |
| Holiday or weekend | server only; the runner is not started (not required) | tested: Saturday, Thanksgiving |

**Why no catch-up, and the guard:** a late catch-up run could start the runner after the close. The classifier reads
every run of a session date (for example I5, the code must be committed at run time; F6, crashes). So an extra run
after a good morning could turn a PASS into INCOMPLETE. `StartWhenAvailable` false stops Task Scheduler from catching
up; the `--scheduled` start window stops everything else. Between the close and the report (16:00-16:20 ET) the plain
start-up would still launch a runner if none were running; the scheduled path never does. A missed morning stays
visibly missed (NOT RUN), and a manual start remains your choice.

**How failures become visible (no paid alerts, no messages sent anywhere):**
- **On the desktop:** the task window shows each step, and on NOT READY, a refusal or exit 3 the day's log opens in
  Notepad.
- **Afterwards:** the log file; Task Scheduler's "Last Run Result" (0/1/2/3), checked by:

```powershell
Get-ScheduledTask -TaskPath '\TradingProject\' | Get-ScheduledTaskInfo | Select-Object LastRunTime, LastTaskResult, NextRunTime
```

- **In the city:** the existing Operations and Market readiness views, which read the records.
- **Not covered:** if the PC is off or you are logged out, nothing runs and nothing can tell you. The session's
  report shows the missing run.

**Must be verified once, on a weekend (Saturday 2026-11-21), by "Run" in Task Scheduler:**
1. The task starts on demand and its window shows the steps.
2. The server window it started **keeps running after the task ends.** If Task Scheduler ended it, O2 needs a small
   launcher change, proposed only after it is observed.
3. On a weekend the runner records "not an XNYS session" and exits, so the test cannot touch any session's record.
   Never test on a weekday evening: it would add a run to that session date.

**What it does not solve:** the PC must be on and logged in by 08:30; NOT READY still needs you; the task reports, it
never repairs.

## 4. O3: move the working copy to `C:\TradingProject`

**Goal:** no file the processes run or write can become an online-only placeholder or be synced while open.

**Checked in advance:** the fingerprint does not depend on the folder (a copy outside OneDrive computed
`6cc6999855edd4f1`); no code or config contains the OneDrive path; the dry-run and paper records stay in
`%LOCALAPPDATA%`.

### 4.0 Inventory (measured 2026-11-18, read-only)

| Item | Now | How it moves |
|---|---|---|
| Code and history | `main` at `e37755d`, 15 commits ahead of `origin` (not pushed); `git fsck` clean | copied with `.git`; HEAD, branch, status and `fsck` compared |
| Uncommitted, kept as is | `dashboard/web/dist-prev-20261115/` (rollback build), `feasibility/spread_measurement/STRESS_STRATUM_PROPOSAL.md`; graph output | copied |
| Ignored configuration | `.env` (keys; never opened by this work), `config/approved_strategies.json`, `config/intended_paper_account.json` | copied; `.env` is the only copy of nothing irreplaceable (keys can be re-issued) |
| Python | 3.15.2 at `C:\Users\othma\AppData\Local\Python\pythoncore-3.15-64`; `.venv` 34 packages, `pip freeze` = `requirements.lock` (0 differences) | **recreated**, never copied |
| Web build | node v26.13.0, npm 11.20.0; `package-lock.json`; `dashboard/web/dist` (live build) | `dist` copied; `node_modules` recreated with `npm ci` |
| Databases (`data\`) | `monitoring/monitor.sqlite` (50,749 rows; 16 MB + WAL), `jobs/jobs.sqlite`, `jobs/desk.sqlite`, `jobs/workflows.sqlite`, `reviews/reviews.sqlite`; lock files `worker.lock`, `desk.lock` | writers stopped; backup-API snapshot; integrity and row counts compared |
| Re-fetchable data | `data\history` (1,629 online-only files), `graphify-out` (247 online-only) | downloaded first, then copied |
| Operations, paper and rehearsal records | `%LOCALAPPDATA%\TradingProject\operations` and `paper_rehearsal` | **not moved**: already outside OneDrive, and the dry-run classifier, the rehearsal and the city read them there. Moving them has no benefit and would risk the acceptance evidence. |

**Online-only today:** 1,897 files: `.git` 1 (the `origin/main` reflog), `dashboard` 8 (`web\preview\dist`), `data`
1,629, `graphify-out` 247, `results` 12. Inside the Claude app these could not be read at all ("the cloud file provider
is not running", although OneDrive.exe was running). In normal PowerShell, step 2 downloads them. The move cannot
start until the count is 0.

**Maintenance window:** Saturday 2026-11-21, starting after 10:00 ET.
- **Planned downtime:** about 45 minutes of no monitoring (stop, then start from the new folder). On a Saturday no
  session, no live capture and no report is affected: the worker makes no API calls while the market is closed.
- **Hard stop:** if the new folder is not verified by 16:00 ET Saturday, roll back (section 5). The old folder then runs
  again on Monday.
- **Never** on a weekday between 08:00 and 16:45 ET.

### 4.1 Runbook (after 16:45 ET on a weekday, or a weekend; never during a session; normal PowerShell)

Set once in that window:

```powershell
$OLD = 'C:\Users\othma\OneDrive\Documents\TradingProject'; $NEW = 'C:\TradingProject'; $BK = "C:\TradingProject_migration_$(Get-Date -Format yyyyMMdd)"
```

1. **Preconditions (stop if any fails):**
   - `Test-Path $NEW` and `Test-Path $BK` are both False;
   - no runner is active, checked with the command below;
   - the day's monitoring report is finalized.

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*trading.*' } | Select-Object ProcessId, CommandLine
```

2. **Download everything:** right-click `TradingProject` → *Always keep on this device*; then confirm no placeholder
   is left (expect 0):

```powershell
(Get-ChildItem $OLD -Recurse -File -Force | Where-Object { ($_.Attributes.value__ -band 0x400000) -or ($_.Attributes.value__ -band 0x1000) }).Count
```

3. **Stop writers, in order:**
   1. `python -m trading.monitor stop` (from `$OLD`); the worker exits within about a second. This stores
      desired = "stopped"; step 8 sets it back.
   2. Stop the city server (Ctrl+C in its window). If Ctrl+C does not stop it, identify it by port first.
   3. Re-run the step-1 process check: expect no `trading.*` process.
4. **Consistent database backup** with SQLite's backup API (safe even if a file were open), read-only connections,
   then an integrity check of every copy:

```powershell
New-Item -ItemType Directory $BK | Out-Null; & "$OLD\.venv\Scripts\python.exe" "$OLD\ops\snapshot_backup.py" --dest $BK
```

   Expect `ok` for every database (desk, jobs, workflows, monitor, reviews) and the final line `OK: 5 database(s) ok`.
   It writes `$BK\<date>\` and never overwrites one.
5. **File manifest of the old folder** (every file except the environments that are recreated; hashing also proves
   every file is readable):

```powershell
Get-ChildItem $OLD -Recurse -File -Force | Where-Object { $_.FullName -notmatch '\\(\.venv|node_modules|__pycache__|\.pytest_cache)\\' } | ForEach-Object { [pscustomobject]@{ rel = $_.FullName.Substring($OLD.Length); bytes = $_.Length; sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash } } | Export-Csv "$BK\manifest_old.csv" -NoTypeInformation
```

6. **Copy** (copies only; never deletes the source; includes git-ignored files such as `.env`, `data`, `results`,
   `config`, `dashboard\web\dist`):

```powershell
robocopy $OLD $NEW /E /COPY:DAT /DCOPY:T /R:1 /W:1 /XD .venv node_modules __pycache__ .pytest_cache /LOG:"$BK\robocopy.log"
```

   Robocopy exit codes 0-7 mean success; 8 or more means stop and roll back.
   Do not add `/XF *.lock` or similar wildcards: in the isolated validation such a filter silently dropped
   `requirements.lock`. The `git status` comparison caught it, and the manifest alone did not.
7. **Recreate, never copy, the environments.** A virtual environment holds absolute paths. Both commands below
   **download** packages: 34 from PyPI pinned by `requirements.lock`, and the npm packages pinned by
   `package-lock.json`. Approving O3 approves exactly these downloads.

```powershell
& 'C:\Users\othma\AppData\Local\Python\pythoncore-3.15-64\python.exe' -m venv "$NEW\.venv"; & "$NEW\.venv\Scripts\python.exe" -m pip install -r "$NEW\requirements.lock"
```

```powershell
Set-Location "$NEW\dashboard\web"; npm ci; npm run build
```

8. **Verify before anything runs from the new folder** (all must hold; otherwise roll back, section 5):

| Check | Command or method | Expected |
|---|---|---|
| Same files | manifest of `$NEW` (step 5 command with `$NEW`, to `manifest_new.csv`), compared with `Compare-Object` on `rel,bytes,sha256` | no differences, except the rebuilt `dashboard\web\dist` |
| Git state | `git -C $NEW status --short`, `rev-parse HEAD`, `rev-parse --abbrev-ref HEAD` vs the same in `$OLD`; `git -C $NEW fsck --full --no-dangling` | identical; fsck exit 0 |
| Environment | `& "$NEW\.venv\Scripts\python.exe" -m pip freeze` vs `requirements.lock` | identical |
| Tests | `& "$NEW\.venv\Scripts\python.exe" -m pytest -q` (from `$NEW`) | all pass |
| Fingerprint | `& "$NEW\.venv\Scripts\python.exe" -c "from trading.operations.runner import code_fingerprint as f; print(f())"` | `6cc6999855edd4f1` |
| Databases | integrity check on `$NEW\data\**\*.sqlite` | `ok`; row counts equal to the backup |
| Single instance | `python -m trading.startup --check-only` from `$NEW` | reports nothing running |

9. **Start from the new folder:** `python -m trading.monitor start`, then `python -m trading.startup`. Check
   that one server and one worker are running, the worker's heartbeat is fresh, and the city loads.
10. **Retire the old folder so it can never be started:**

```powershell
Rename-Item $OLD 'TradingProject_OLD_do_not_run'
```

    Keep it unchanged until five sessions have run from `$NEW`. Only one copy may ever run: two copies would mean
    two monitoring databases.
11. **Update** `docs/OPERATIONS.md` (`Set-Location`) and, if O2 is approved, register the task with the new path.
    Claude desktop sessions must then be opened on `C:\TradingProject`.

### 4.2 What could be lost, and how each is covered

| Item | Covered by |
|---|---|
| Committed code and history | `.git` copied, plus manifest and `git status` comparison |
| Uncommitted changes and ignored files (`.env`, `config`, `data`, `results`, `research` run outputs) | robocopy plus manifest hashes |
| Monitoring and job databases | stopped writers, backup API copy, integrity check, row counts |
| Dry-run and paper records | not moved (`%LOCALAPPDATA%`) |
| `.venv`, `node_modules` | recreated from `requirements.lock` and `package-lock.json`, verified with pip freeze and tests |

## 5. Rollback (any time before step 10, or after it)

1. Stop the new folder's processes: `python -m trading.monitor stop`, then Ctrl+C on the server.
2. If step 10 was done, rename it back:

```powershell
Rename-Item 'C:\Users\othma\OneDrive\Documents\TradingProject_OLD_do_not_run' 'TradingProject'
```

3. From the old folder, run `python -m trading.monitor start`, then `python -m trading.startup`.
4. **Records written in the new folder after the move** (monitoring minutes, reports) are **not** carried back
   automatically. Keep `C:\TradingProject` as it is and copy its `data\monitoring\monitor.sqlite` into the old folder
   only with the backup command in step 4, after both are stopped. Report amendments stay amend-only.
5. Nothing in `%LOCALAPPDATA%` changes in either direction.

## 6. Backup outside live syncing (part of O3)

After the move, OneDrive no longer copies the project.
- **Code:** git is the backup; pushing is your decision.
- **Irreplaceable records:**
  - the monitoring database (live capture cannot be re-fetched);
  - the job, desk and workflow databases;
  - `config`, `results`, and `.env`.

  `.env` is optional, and its keys can be re-issued instead.
- **Re-fetchable:** `data\history`, which can be fetched again from its manifests.

**Snapshot command** (`ops/snapshot_backup.py`; run by hand after 17:00 ET; scheduling it is a separate decision):

```powershell
.\.venv\Scripts\python.exe ops\snapshot_backup.py --dest "$env:USERPROFILE\OneDrive\Backups\TradingProject"
```

What it does:
- **Databases:** copies every `data\**\*.sqlite` with SQLite's backup API from a **read-only** connection. The copy is
  consistent while the worker writes, and the live file is not modified.
- **Integrity:** checks each copy (`pragma integrity_check`) and records its row counts.
- **Folders:** copies `config` and `results`, never `.env`.
- **Write-then-rename:** it writes `<dest>\<date>.partial` and renames it to `<dest>\<yyyy-mm-dd>` only when every
  check passes. OneDrive therefore syncs only finished, closed copies, never a database being written.
- **Failure:** an unreadable file fails the snapshot (exit 1), including an online-only one. It never overwrites a
  date, and prunes nothing on failure.
- **Retention:** after a complete snapshot it keeps the newest 14 dated folders and touches nothing else.

Validated against the live databases while the worker was running (section 9): 5 of 5 `ok`. Size today: about
25 MB per night.

## 7. Suggested order

1. **Saturday 2026-11-21:** O3 (move, verify), then O2 (import the task with the new path), then the weekend
   test from section 3.
2. **Monday 2026-11-23:** first scheduled session.

The streak is 1 of 5. The move does not change the fingerprint, so it does not restart the count. The earliest five
consecutive PASS sessions are 11-18 (done), 11-19, 11-20, 11-23 and 11-24, provided 11-19 and 11-20 are started on time
by hand.

## 9. Isolated validation (2026-11-18, 22:13 ET; scratch folder only, production untouched)

The runbook was rehearsed into a throwaway folder outside OneDrive. The project was only read; the live worker and
server kept running; nothing was stopped, started, registered or moved.

| Check | Result |
|---|---|
| Database snapshot from read-only connections, worker running | 5 of 5 `ok` (monitor 50,749 rows, jobs 34, desk 105, workflows 6, reviews 1) |
| Same databases in the copy | integrity `ok`, row counts equal to the snapshot, all 5 |
| File manifest (SHA-256), 2,139 files | equal, except `data\monitoring\worker.log`, which the running worker holds open (stopped first in the real window) |
| Git | HEAD and branch equal; status (excluding graph output) equal; `fsck --full` exit 0 |
| Fingerprint, computed from the copy | `6cc6999855edd4f1`, code loaded from the copy |
| Full test suite, run from the copy | 834 passed, 0 failed (8 min 20 s; the existing environment's interpreter, code from the copy) |
| New environment from the recorded interpreter | `venv` created, Python 3.15.2; package install not run (a download; part of O3) |
| Retire by rename, then roll back by renaming back | retired name present, original gone; after renaming back, 0 manifest differences |
| Task definition | parses; command `C:\TradingProject\.venv\Scripts\python.exe -m trading.startup --scheduled`; **0 tasks registered** |
| Start window guard | 11 times tested offline, including 09:25:00, 16:05, the evening, an early close, a Saturday and Thanksgiving |

**Not covered by the scratch run** (excluded so that nothing was downloaded or locked):
- online-only files: 1,897, listed in 4.0;
- `.env`, never copied by this work;
- the live database files themselves, copied through the snapshot instead;
- `pip install` and `npm ci`;
- the weekend task test, section 3;
- starting the city and worker from the new folder.

These are steps of the approved window, each with its own check in 4.1 step 8.

**Two defects were found and fixed in the package itself, not in production:**
1. The snapshot crashed on online-only files; it now fails cleanly.
2. A lock-file filter dropped `requirements.lock`. The runbook warns against such filters.

## 10. Approval request (one decision: O3 then O2, Saturday 2026-11-21)

**APPROVED by the owner on 2026-11-18** for Saturday 2026-11-21 after 10:00 ET, with eight checkpoints (download everything first, stop only confirmed processes, copy and keep the source, recreate from the locks, verify, start without duplicates, register and test the task, keep rollback). Maintenance only, not trading. The exact commands are in `docs/MIGRATION_RUNBOOK_2026-11-21.md`. Not yet carried out.

**Approve (or decline) all of the following:**

1. **Move (O3), Saturday 2026-11-21 after 10:00 ET, run by you in normal PowerShell** following 4.1. In order:
   1. download all online-only files;
   2. `monitor stop`, then stop the server;
   3. snapshot to `C:\TradingProject_migration_20261121`;
   4. manifest;
   5. robocopy to `C:\TradingProject`;
   6. recreate `.venv` (34 pinned PyPI packages) and `node_modules`, then `npm run build`;
   7. verify (step 8 table);
   8. start from the new folder;
   9. rename the old folder to `TradingProject_OLD_do_not_run`.

   **Downtime:** about 45 minutes without monitoring, on a non-session day. **Not changed:**
   - `%LOCALAPPDATA%` records;
   - dry-run code and fingerprint;
   - acceptance rules;
   - order settings (disabled).
2. **Scheduled start (O2), same day, after the move is verified:** register `ops/morning_startup.xml` as
   `\TradingProject\Morning startup` (the `Register-ScheduledTask` command in section 3), as your account, without
   administrator rights. Then the weekend "Run" test: the server window must survive the task's end. If it does not,
   unregister it and report.
3. **No power-setting change.** The plan already never sleeps on mains, and wake timers stay disabled.

**Verification (all must hold):**
- the step 8 table: manifest, git, `pip freeze` = lock, full suite passes, fingerprint `6cc6999855edd4f1`,
  5 databases `ok` with equal rows, `--check-only` shows nothing running before the start;
- after the start: one server on 8765, one worker with a fresh heartbeat, the city loads;
- after O2: `Get-ScheduledTaskInfo` shows the next run Monday 08:30 and `startup_2026-11-21.log` exists.

**Rollback:**
- **O3:** section 5, rename back and start from the old folder. Tested in scratch.
- **O2:** `Unregister-ScheduledTask` (section 3).
- **Records:** none in `%LOCALAPPDATA%` is touched either way.
- **Monitoring minutes:** any written in the new folder before a rollback are copied back only with the snapshot
  command, after both copies are stopped.

**This authorizes nothing about trading:**
- no order, cancellation or account change;
- no authorization file, test date or policy change;
- no research fetch, and no change to the acceptance count.

Monday 2026-11-23 is then the first scheduled session. The streak continues only if 11-19 and 11-20 are started on time
by hand.

## 11. Unchanged by this proposal

The dry-run code, the acceptance rules and the fingerprint; the rule "start from normal PowerShell, never from a
Claude terminal"; the execution boundary (no orders, no authorization). Nothing is installed or moved by writing this
document.
