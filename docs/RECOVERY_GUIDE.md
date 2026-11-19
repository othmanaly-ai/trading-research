# Operational recovery guide (short)

Written 2026-11-18. It points to controls that already exist and are tested; it adds none. Two parts that must not be
mixed:
- **Part A, now:** monitoring and the dry run. **No order exists and none can be sent:** submission is disabled, there is
  no authorization file and no test date.
- **Part B, later:** recovery inside a future paper-order session the owner has authorized. **Not authorized today.**
  Until it is, the Part B situations cannot arise from this system.

Rules for both parts:
- Always use a normal PowerShell window in the project folder, never a Claude desktop terminal.
- Look before acting. **Never kill a process you have not identified.**
- Nothing here sends, cancels or closes a broker order.

## Part A: now (monitoring and dry run)

**First step, always** (it starts nothing):

```powershell
.\.venv\Scripts\python.exe -m trading.startup --check-only
```

### A1. City server unavailable (the city page does not load; port 8765)

1. Follow `docs/OPERATIONS.md`, "Recovering the production city server": identify the processes and the port owner,
   then run `python -m trading.startup`. It reuses healthy parts and starts only the missing server.
2. The worker keeps running without the server (verified 2026-11-18), but nothing supervises it meanwhile. Restore the
   server the same day.
3. **During a session:** the dry-run runner does not need the server. Leave the runner alone.

### A2. Monitoring worker stopped, or its heartbeat stale

1. Check it: `python -m trading.monitor status`, or the city's Market readiness ("Worker heartbeat" at most 20 s old).
2. Desired state "paused" or "stopped" means it was stopped by request. Start it with
   `python -m trading.monitor start`; the server's supervisor launches it within about 15 s.
3. Desired state "running" with no heartbeat: the supervisor relaunches it by itself if the server is up. If the
   server is down, fix A1 first.
4. **Two workers:** never kill either one. The OS lock already stops the second from polling. Report it.
5. Minutes missed live stay missed. A later IEX re-fetch is recorded as a revision, never as live capture. Report
   corrections are amend-only (`python -m trading.monitor correct-reports`).

### A3. Broker or data service unavailable (Alpaca not answering, refusing, or rate-limiting)

1. **Monitoring:** the worker backs off and records an incident. It **never switches feeds** and never invents bars;
   the readiness view shows DISCONNECTED or the error. Wait; it resumes on its own. If access stays refused (401/403),
   check the keys in `.env` yourself. Never paste them into chat.
2. **Dry run:** a failed pre-open check (`python -m trading.operations preflight`) is recorded and the session cannot
   PASS. That is the correct outcome: missing evidence is never a pass. Do not rerun anything after the close to
   "repair" a session.
3. **Read-only rehearsal:** a failed request is counted and reported as UNAVAILABLE, never retried
   (`python -m trading.paper_adapter rehearse`).

### A4. Runner stalled, or the morning start missed

1. Stalled: readiness says "STALLED". Do not start a second runner. Close that window (Ctrl+C); the session becomes
   INTERRUPTED. Evidence: `runner_startup.json`, `runner.log` and `runner_faults.log` in
   `%LOCALAPPDATA%\TradingProject\operations`.
2. Missed start: starting late is your choice and is recorded as a late start (I2). The scheduled start, if approved
   (proposal O2), never launches anything at or after 09:25 ET on a session day, so it cannot change a session's
   classification.

## Part B: a future authorized paper-order session (NOT authorized; for review only)

These controls are built and tested **offline only**. Each value below is the owner setting recorded on 2026-11-17
(item 17) in `trading/execution_lab/policy.py` (`APPROVED`) and `session_limits.py`. None of them authorizes a session.

| Situation | What the system does (existing control) | What you do |
|---|---|---|
| **Unknown submission outcome** (no answer after a send) | The order becomes UNKNOWN. It counts as pending exposure, blocks new entries, and is **never resubmitted**. It is looked up only by its client order id. After 120 s (A4) it is escalated to you on the attention list. | Check Alpaca's own paper dashboard. Kill switch on: `python -m trading.operations kill-switch on --reason "..."`. |
| **Cancellation not confirmed** | CANCEL_PENDING is not cancelled: fills that arrive meanwhile count, and only a broker confirmation ends it. After 60 s (A5) the order is re-read and escalated; the session halts ("cancellation not confirmed"). | Same: check the dashboard; do not send another cancel by hand unless A8's emergency exception applies. |
| **Position still open, or unprotected** | After 60 s without a confirmed protective stop (A3), action `block_and_alert`: entries are blocked and you are alerted. The exposure itself continues until a stop or an exit is confirmed. After an emergency stop, A6 `leave_for_owner`: **no automatic liquidation**; an existing protective stop is kept. | Close it yourself in Alpaca's paper dashboard (documented emergency cleanup, A8), then run read-only reconciliation. |
| **Broker unavailable mid-session** | Polling tolerates the outage. A write whose outcome is unknown becomes UNKNOWN (above). A halted or expired session with anything open keeps polling and reconciling read-only (`observe_until_resolved`) until broker and ledger agree nothing is open, or you press Ctrl+C. | Wait, or press Ctrl+C. Ctrl+C ends observation only; it does not close anything. |
| **Test-loss trigger** | At a $5.00 loss (realized plus marked, fees included) the session stops entries. This is a trigger, not a guaranteed maximum loss. | Review before any further session. |

**The `observe` command is a session-recovery tool, not a read-only check.** It creates today's paper-session ledger
and builds a write-capable transport (documented interface hazard). Use it only to recover an authorized session. For
a read-only look at the account, use `rehearse` (GET only, at most 12 requests).

Resetting the kill switch or an emergency stop: you only, with a written reason, after a clean reconciliation (A7).
