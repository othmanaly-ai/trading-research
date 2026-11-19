# Reliable morning start-up and the OneDrive move: PROPOSAL (nothing installed, nothing moved)

Written 2026-11-17; completed 2026-11-18 with the exact task definition, the move runbook, verification, rollback and
backup. **Status: proposed only.** No scheduled task exists, no power setting was changed, no file was moved. Two owner
decisions: **O2** (scheduled start, section 3) and **O3** (move out of OneDrive, sections 4-6). Neither changes the
dry-run code, its acceptance rules or the fingerprint `6cc6999855edd4f1`.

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

**Exact definition (to import; NOT imported).** Save as `C:\TradingProject\ops\morning_startup.xml` (after O3; without
O3, replace `C:\TradingProject` with the OneDrive path):

```xml
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>TradingProject: python -m trading.startup (reuses healthy processes; never kills or restarts)</Description></RegistrationInfo>
  <Triggers>
    <CalendarTrigger><StartBoundary>2026-11-23T08:30:00</StartBoundary><Enabled>true</Enabled>
      <ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek><Monday/><Tuesday/><Wednesday/><Thursday/><Friday/></DaysOfWeek></ScheduleByWeek></CalendarTrigger>
    <CalendarTrigger><StartBoundary>2026-11-23T09:05:00</StartBoundary><Enabled>true</Enabled>
      <ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek><Monday/><Tuesday/><Wednesday/><Thursday/><Friday/></DaysOfWeek></ScheduleByWeek></CalendarTrigger>
  </Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>false</StartWhenAvailable>
    <WakeToRun>false</WakeToRun>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <ExecutionTimeLimit>PT20M</ExecutionTimeLimit>
    <AllowHardTerminate>true</AllowHardTerminate>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled><Hidden>false</Hidden><Priority>7</Priority>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>C:\TradingProject\.venv\Scripts\python.exe</Command>
    <Arguments>-m trading.startup</Arguments>
    <WorkingDirectory>C:\TradingProject</WorkingDirectory>
  </Exec></Actions>
</Task>
```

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

**Why no catch-up:** a late catch-up run could start the runner after the close. The classifier reads every run of a
session date (for example I5, the code must be committed at run time; F6, crashes). So an extra run after a good
morning could turn a PASS into INCOMPLETE. A missed morning stays visibly missed (NOT RUN), and a manual start remains
your choice.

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
4. **Consistent database backup** (SQLite's backup API, safe even if a file were open), then an integrity check:

```powershell
New-Item -ItemType Directory $BK | Out-Null; & "$OLD\.venv\Scripts\python.exe" -c "import sqlite3,pathlib,sys; o=pathlib.Path(sys.argv[1]); b=pathlib.Path(sys.argv[2]); [ (b/p.relative_to(o)).parent.mkdir(parents=True,exist_ok=True) or (lambda s,d:(s.backup(d),d.close(),s.close()))(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True),sqlite3.connect(b/p.relative_to(o))) for p in o.glob('data/**/*.sqlite')]; print([ (str(p.relative_to(b)), sqlite3.connect(p).execute('pragma integrity_check').fetchone()[0]) for p in b.rglob('*.sqlite')])" $OLD $BK
```

   Expect `ok` for every database: monitor, jobs, desk, workflows, reviews.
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
7. **Recreate, never copy, the environments** (a virtual environment holds absolute paths):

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
| Git state | `git -C $NEW status --short` and `git -C $NEW log -1` vs the same in `$OLD` | identical |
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

**Proposed nightly snapshot** (manual command first; scheduling it is a separate decision). After 17:00 ET, a dated
folder `%USERPROFILE%\OneDrive\Backups\TradingProject\<yyyy-mm-dd>\` receives:
- SQLite backup-API copies of every `data\**\*.sqlite`, opened read-only, with an integrity check;
- a robocopy of `config` and `results`.

OneDrive then syncs only these finished, closed files, never an open database. Keep 14 days, and delete older
folders only after the newest one's integrity check says `ok`. Estimated size today: about 25 MB per night.

## 7. Suggested order

1. **Saturday 2026-11-21:** O3 (move, verify), then O2 (import the task with the new path), then the weekend
   test from section 3.
2. **Monday 2026-11-23:** first scheduled session.

The streak is 1 of 5. The move does not change the fingerprint, so it does not restart the count. The earliest five
consecutive PASS sessions are 11-18 (done), 11-19, 11-20, 11-23 and 11-24, provided 11-19 and 11-20 are started on time
by hand.

## 8. Unchanged by this proposal

The dry-run code, the acceptance rules and the fingerprint; the rule "start from normal PowerShell, never from a
Claude terminal"; the execution boundary (no orders, no authorization). Nothing is installed or moved by writing this
document.
