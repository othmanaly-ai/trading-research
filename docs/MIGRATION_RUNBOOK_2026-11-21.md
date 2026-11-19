# Saturday 2026-11-21: move to C:\TradingProject and register the morning task (owner-approved maintenance)

Approved by the owner on 2026-11-18 for Saturday 2026-11-21 after 10:00 ET, subject to the eight checkpoints below. This
authorizes the maintenance work only. It does **not** authorize:
- trading, orders, or any change to order authorization;
- changes to power settings, credentials, trading limits or acceptance rules.

Background and the reasons for each choice: `docs/STARTUP_RELIABILITY_PROPOSAL.md`.

**How to use this page:**
- Run every command in **normal Windows PowerShell** (Start menu), never in a Claude desktop terminal.
- After each checkpoint, paste its output to Claude for review before going on.
- **STOP** means: do not continue; paste the output. Nothing done before a STOP needs undoing: the original folder is
  never changed until checkpoint 6, and is never deleted.
- Before checkpoint 6, close everything that has the old folder open: Claude desktop sessions on this project, VS Code,
  and Explorer windows. Windows cannot rename a folder that is in use.

`ops/migration_check.py` does the checks. It only reads; it never prints a secret, and an unreadable file is always a
STOP, never skipped.

## Set once (repeat if you open a new window)

```powershell
$OLD = 'C:\Users\othma\OneDrive\Documents\TradingProject'; $NEW = 'C:\TradingProject'; $BK = 'C:\TradingProject_migration_20261121'; $PYREC = 'C:\Users\othma\AppData\Local\Python\pythoncore-3.15-64\python.exe'; $OPY = "$OLD\.venv\Scripts\python.exe"; $NPY = "$NEW\.venv\Scripts\python.exe"
```

**Before you start** (expect `False`, `False`, then a Saturday date at or after 10:00):

```powershell
Test-Path $NEW; Test-Path $BK; Get-Date -Format 'dddd yyyy-MM-dd HH:mm'
```

Record the baseline: the latest dry-run record, which must be identical at the end.

```powershell
Set-Location $OLD; & $OPY -m trading.operations status; & $OPY -m trading.operations acceptance; git log -1 --format='%h %s'
```

## Checkpoint 1: every cloud-only file downloaded

```powershell
attrib +P -U /S /D "$OLD\*"
```

This is OneDrive's "Always keep on this device"; it downloads about 1,900 files. Then repeat the check below until it
says PASS. It never opens or downloads anything itself.

```powershell
& $OPY "$OLD\ops\migration_check.py" placeholders --root $OLD
```

- **PASS:** `cloud-only files: 0`.
- **STOP:** the count stops falling for 15 minutes. Check that OneDrive is signed in and not paused.

## Checkpoint 2: confirmed processes stopped, consistent backup

**2a. Identify** every TradingProject process (expect the server pair and the worker pair, all with paths under `$OLD`;
on a Saturday no `trading.operations run`):

```powershell
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -match 'trading\.' } | Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine | Format-List
```

**STOP** if any line shows `trading.operations run` or `trading.paper_adapter`, or a path you do not recognise.

**2b. Stop the worker by request.** This stores desired = "stopped", and checkpoint 6 sets it back.

```powershell
Set-Location $OLD; & $OPY -m trading.monitor stop; Start-Sleep 5; & $OPY -m trading.monitor status
```

**2c. Stop the city server:** press Ctrl+C in its window. Then confirm nothing listens on 8765 (expect no output):

```powershell
Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Select-Object OwningProcess
```

If something still listens, show it. Do not stop it by hand yet; paste the output.

```powershell
Get-CimInstance Win32_Process -Filter "ProcessId=$((Get-NetTCPConnection -LocalPort 8765 -State Listen).OwningProcess)" | Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine | Format-List
```

**2d. Confirm** the 2a command now prints nothing. Preview servers (`--read-only-preview`) must be closed as well.
**STOP** if anything remains.

**2e. Consistent backup.** Expect 5 lines `ok` and `OK: 5 database(s) ok`:

```powershell
& $OPY "$OLD\ops\snapshot_backup.py" --dest $BK
```

**2f. Manifest** of the original. Expect `PASS: every file read`:

```powershell
& $OPY "$OLD\ops\migration_check.py" manifest --root $OLD --out "$BK\manifest_old.csv"
```

## Checkpoint 3: copy, original preserved

```powershell
robocopy $OLD $NEW /E /COPY:DAT /DCOPY:T /R:1 /W:1 /XD .venv node_modules __pycache__ .pytest_cache /LOG:"$BK\robocopy.log"; "robocopy exit code $LASTEXITCODE"
```

**PASS:** exit code 0 to 7. **STOP:** 8 or more. The copy carries the full `.git` history, `.env`, `config`, `data`,
`results` and the uncommitted files. Next, confirm the copy is identical (expect `PASS: identical file sets`):

```powershell
& $OPY "$OLD\ops\migration_check.py" manifest --root $NEW --out "$BK\manifest_new.csv"; & $OPY "$OLD\ops\migration_check.py" compare "$BK\manifest_old.csv" "$BK\manifest_new.csv"
```

## Checkpoint 4: environments recreated from the locks (no upgrades)

**Python.** Expect `3.15.2`:

```powershell
& $PYREC -c "import sys; print(sys.version.split()[0])"
```

Then create the environment and install from the lock. `--no-deps` installs exactly the 34 pinned versions and
nothing else. Expect `No broken requirements found`:

```powershell
& $PYREC -m venv "$NEW\.venv"; & $NPY -m pip install --no-deps -r "$NEW\requirements.lock"; & $NPY -m pip check
```

**Frontend.** Expect node `v26.13.0`. `npm ci` installs exactly `package-lock.json`. The build must end without errors.

```powershell
Set-Location "$NEW\dashboard\web"; node --version; npm ci; npm run build; Set-Location $NEW
```

**STOP** on any install or build error. Do not run `npm install`, `npm update` or `pip install --upgrade`.

## Checkpoint 5: verification of the new folder

**5a. All checks.** Expect every line PASS and `N of N checks passed`. It covers:
- interpreter, version, and `pip freeze` = lock;
- git HEAD, branch, status and `fsck`;
- `.env` with both key names set (values never shown);
- the config files, and the authorization file absent;
- 5 databases `ok` with row counts equal to the backup;
- the operations records path unchanged in `%LOCALAPPDATA%`;
- the fingerprint `6cc6999855edd4f1`;
- the frontend build.

```powershell
Set-Location $NEW; & $NPY ops\migration_check.py verify --old $OLD --new $NEW --snapshot (Get-ChildItem $BK -Directory | Where-Object Name -match '^\d{4}-\d{2}-\d{2}$').FullName
```

**5b. Full test suite** (about 9 minutes). Expect `passed` and no `failed`:

```powershell
& $NPY -m pytest -q
```

**5c. Late-start refusal, on the installed code.** This starts and reads nothing, so no acceptance session is touched.
Expect, in order:
- 08:30 Monday: exit 0;
- 09:25 Monday: exit 3;
- 16:05 Monday, after the close: exit 3;
- Thanksgiving: exit 0 (no session; the runner is never started).

```powershell
foreach ($t in '2026-11-23T08:30:00-05:00','2026-11-23T09:25:00-05:00','2026-11-23T16:05:00-05:00','2026-11-26T10:00:00-05:00') { & $NPY -m trading.startup --window-check-at $t; "exit $LASTEXITCODE" }
```

**STOP** on any FAIL.

## Checkpoint 6: retire the original, start the new copy, no duplicates

**6a. Retire the original.** It is kept unchanged as rollback material; renaming means nothing can start it by its
path. Close everything open in it first. If Windows says it is in use, pause OneDrive syncing for 2 hours (OneDrive
icon → Settings → Pause) and try again.

```powershell
Set-Location C:\; Rename-Item $OLD 'TradingProject_OLD_do_not_run'; Test-Path $OLD
```

Expect `False`.

**6b. Start the new copy:**

```powershell
Set-Location $NEW; & $NPY -m trading.monitor start; & $NPY -m trading.startup
```

Expect:
- `order submission blocked`;
- the server started in its own window;
- worker heartbeat OK;
- runner `no session today` (SKIP);
- `READY (no session in progress now)`.

**6c. Exactly one of each, all from the new folder.** Expect one server pair with `--port 8765` and one worker pair,
every `ExecutablePath` under `C:\TradingProject\.venv`, and the listener's process being that server:

```powershell
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -match 'trading\.' } | Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine | Format-List; Get-NetTCPConnection -LocalPort 8765 -State Listen | Select-Object OwningProcess
```

**6d. Records, readiness and orders.** Expect:
- the same latest run and acceptance as the baseline;
- worker count and heartbeat PASS;
- the authorization file absent (`False`).

```powershell
& $NPY -m trading.operations status; & $NPY -m trading.operations acceptance; (Invoke-RestMethod http://127.0.0.1:8765/api/monitor/readiness).checks | Select-Object id, status, summary | Format-Table -AutoSize; Test-Path "$NEW\config\paper_order_test_authorization.json"
```

Open http://127.0.0.1:8765 and check that the city loads.

**STOP** and run the rollback if:
- any process runs from `TradingProject_OLD_do_not_run`;
- two worker pairs or two servers appear;
- the records differ from the baseline.

Do not kill anything that you have not identified.

## Checkpoint 7: register the task, then test it on the weekend

**7a. Register** only after checkpoints 5 and 6 passed:

```powershell
Register-ScheduledTask -TaskPath '\TradingProject\' -TaskName 'Morning startup' -Xml (Get-Content -Raw "$NEW\ops\morning_startup.xml")
```

If it says "Access is denied", **STOP**. Do not use an administrator window without a new decision.

**7b. Verify exactly what was registered:**

```powershell
$t = Get-ScheduledTask -TaskPath '\TradingProject\' -TaskName 'Morning startup'; $t.Actions | Format-List Execute, Arguments, WorkingDirectory; $t.Principal | Format-List UserId, LogonType, RunLevel; $t.Triggers | Format-List StartBoundary, DaysOfWeek, Enabled; $t.Settings | Format-List MultipleInstances, StartWhenAvailable, WakeToRun, ExecutionTimeLimit, DisallowStartIfOnBatteries
```

Expect:

| Field | Value |
|---|---|
| Execute | `C:\TradingProject\.venv\Scripts\python.exe` |
| Arguments | `-m trading.startup --scheduled` |
| WorkingDirectory | `C:\TradingProject` |
| UserId | `othma` (may show as `OTHMAN\othma`) |
| LogonType | `Interactive` |
| RunLevel | `Limited` |
| Triggers | two, at `2026-11-23T08:30:00` and `T09:05:00`, DaysOfWeek `62` (Monday-Friday) |
| MultipleInstances | `IgnoreNew` |
| StartWhenAvailable | `False` |
| WakeToRun | `False` |
| ExecutionTimeLimit | `PT20M` |
| DisallowStartIfOnBatteries | `False` |

**7c. Weekend run: launched services must survive the task's end.** On a Saturday the runner is never started, so no
acceptance session is created or changed.
1. Stop the city server with Ctrl+C in its window. The worker keeps running. Confirm the port is free with the 2c
   command.
2. Run the task:

```powershell
Start-ScheduledTask -TaskPath '\TradingProject\' -TaskName 'Morning startup'
```

   A task window shows the steps and opens the server in its own window.
3. When the task window has closed, wait 2 minutes, then:

```powershell
Get-ScheduledTask -TaskPath '\TradingProject\' -TaskName 'Morning startup' | Get-ScheduledTaskInfo | Format-List LastRunTime, LastTaskResult, NextRunTime; (Get-ScheduledTask -TaskPath '\TradingProject\' -TaskName 'Morning startup').State; Get-NetTCPConnection -LocalPort 8765 -State Listen | Select-Object OwningProcess; Get-Content "$env:LOCALAPPDATA\TradingProject\startup\startup_2026-11-21.log" -Tail 25; & $NPY -m trading.operations status
```

**PASS** when all of these hold:
- `LastTaskResult 0`;
- `State Ready` (the task has ended);
- port 8765 still listening, owned by the server the task started;
- the log shows `start allowed: 2026-11-21: no session` and a runner SKIP;
- the operations status shows the same latest run as the baseline;
- `NextRunTime` is Monday 2026-11-23 08:30.

**STOP:** if the server died when the task ended, unregister the task (rollback, below) and paste the output.

## Checkpoint 8: rollback stays available

Keep `C:\Users\othma\OneDrive\Documents\TradingProject_OLD_do_not_run` and `C:\TradingProject_migration_20261121`
unchanged until both hold:
- five sessions have run from `C:\TradingProject`;
- the scheduled start has reported READY (`LastTaskResult 0`) on at least one session morning.

Claude desktop sessions for this project must from now on be opened on `C:\TradingProject`.

**Rollback** (any time). First the task, if registered:

```powershell
Unregister-ScheduledTask -TaskPath '\TradingProject\' -TaskName 'Morning startup' -Confirm:$false
```

Then stop the new copy. Press Ctrl+C in the server window after this command:

```powershell
Set-Location $NEW; & $NPY -m trading.monitor stop
```

Then restore and start the original:

```powershell
Set-Location C:\; Rename-Item 'C:\Users\othma\OneDrive\Documents\TradingProject_OLD_do_not_run' 'TradingProject'; Set-Location $OLD; & $OPY -m trading.monitor start; & $OPY -m trading.startup
```

Rollback notes:
- The original's databases are exactly as they were at checkpoint 2.
- Monitoring minutes recorded in the new copy are not carried back automatically. Copying them back is a separate
  decision, done only with `ops\snapshot_backup.py`, while both copies are stopped.
- Nothing in `%LOCALAPPDATA%` changes in either direction.
