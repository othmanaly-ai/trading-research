"""Release checklist toward a REVIEWABLE real-money release candidate. Read-only; it runs nothing and approves nothing.

Four categories are judged SEPARATELY; passing one never implies another:
  operational reliability · broker execution · strategy performance · owner authorization
plus the live-release boundary (what a later live release would need; live trading stays technically unavailable).

Statuses (one per requirement):
  VERIFIED                 implemented and verified where it matters (for execution controls: at the paper broker
                           AND authorized; nothing qualifies today)
  TESTED_OFFLINE           implemented and tested OFFLINE only (synthetic fixtures, fake or simulated broker); never
                           exercised against Alpaca's paper API and not authorized
  IMPLEMENTED_UNVERIFIED   implemented, but the evidence that would verify it does not exist yet
  MISSING                  not implemented / no evidence
  OWNER_DECISION           waits for an owner decision (the decision id is named)

Execution items also carry four separate STAGES (2026-11-16): implemented · tested offline · tested against paper ·
authorized. Each stage is YES or NO with its evidence; one stage never implies another. "Authorized" is read from the
records (policy and session-limit values) and is never YES because a file exists: the dashboard cannot validate the
written authorization (only the paper session's offline `check` command and the session's own gate do).

Rules: statuses that depend on records (dry-run acceptance, the intended-account file, the authorization file, approved
strategies, execution-policy and session-limit values) are read from those records each time; missing or unreadable
records never count as VERIFIED. Every item names evidence files that exist in the project (a test enforces it) or the
decision it waits for. Test counts are never a readiness claim. Human-readable copy: docs/RELEASE_CHECKLIST.md.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

LABELS = {"VERIFIED": "Implemented and verified", "TESTED_OFFLINE": "Implemented and tested offline only (not at a broker)",
          "IMPLEMENTED_UNVERIFIED": "Implemented but unverified", "MISSING": "Missing",
          "OWNER_DECISION": "Awaiting an owner decision"}
NOT_AT_PAPER = "NO: no supervised paper session has run; nothing has been sent to Alpaca's paper API"
CATEGORIES = [
    ("operational", "Operational reliability", "Does the system run its sessions on time, record evidence and recover?"),
    ("execution", "Broker execution (paper)", "Can orders be placed, tracked, reconciled and stopped correctly?"),
    ("strategy", "Strategy performance", "Is there tested evidence of an edge after costs?"),
    ("authorization", "Owner authorization", "Has the owner approved, in writing, what would run?"),
    ("live", "Live-release boundary", "What a later live release would require. Live trading is technically unavailable."),
]

OFF = "offline, synthetic fixtures and an injected fake or simulated transport; nothing at a broker"


def _i(cat, iid, req, status, evidence, scope="", decision=None, note=""):
    return {"category": cat, "id": iid, "requirement": req, "status": status, "label": LABELS[status],
            "evidence": list(evidence), "scope": scope, "decision": decision, "note": note}


def _x(iid, req, evidence, tests, scope=OFF, note=""):
    """An execution control implemented in code and tested offline (`tests` names the offline tests). Its authorization
    stage is filled from the records in collect(). Evidence names documents and tests only for the paper session's code:
    the dashboard never names or serves that package's source."""
    it = _i("execution", iid, req, "TESTED_OFFLINE", list(evidence) + list(tests), scope, note=note)
    it["stages"] = {"implemented": "YES: in code; described in " + ", ".join(evidence),
                    "tested_offline": "YES: " + ", ".join(tests) + " (synthetic; fake or simulated broker)",
                    "tested_against_paper": NOT_AT_PAPER, "authorized": None}
    return it


def _authorized_stage() -> str:
    """Whether the paper-test controls are AUTHORIZED, from the records. Never YES because a file exists."""
    from trading.execution_lab.policy import APPROVED
    from trading.execution_lab.session_limits import APPROVED_LIMITS
    unset = [r for r in APPROVED.table() if r["status"] == "UNSET"]
    why = []
    if unset:
        why.append(f"{len(unset)} of {len(APPROVED.table())} execution-policy fields UNSET (A1-A6)")
    if APPROVED_LIMITS.missing():
        why.append(f"{len(APPROVED_LIMITS.missing())} session-limit values UNSET (S1)")
    why.append("no test date chosen (S5; it lives only in the written authorization)")
    why.append("no written authorization validated (S6; the dashboard cannot validate it: run "
               "the paper session's offline `check` command in normal PowerShell; docs/PAPER_MECHANICS_SESSION_PLAN.md)")
    return "NO: " + "; ".join(why)


def _static() -> list[dict]:
    return [
        # ------------------------------------------------ operational reliability
        _i("operational", "OP2", "Session classification rules fixed before evidence (PASS / INCOMPLETE / INTERRUPTED / FAIL)",
           "VERIFIED", ["docs/DRY_RUN_ACCEPTANCE.md", "tests/test_operations_runner.py", "tests/test_operations_gate.py"],
           "rules and their tests; missing evidence is never a pass"),
        _i("operational", "OP3", "One supervised market-data worker; daily evidence report finalized after the close",
           "VERIFIED", ["docs/MONITORING.md", "tests/test_monitor.py", "tests/test_reliability_fixes.py"],
           "stored monitoring reports for 2026-11-11 and 2026-11-12 are FINALIZED with 0 downtime and 0 API failures"),
        _i("operational", "OP4", "On-time start every session without relying on memory (machine on, startup before 09:25 ET)",
           "OWNER_DECISION", ["docs/OPERATIONS.md", "docs/OPERATIONAL_INCIDENTS.md"],
           "2026-11-12 was INCOMPLETE: the PC was shut down overnight and startup ran at 09:30 ET", "O1",
           "Unattended start (a scheduled task) needs a new owner decision; CLAUDE.md forbids installing one without it."),
        _i("operational", "OP5", "Every process stop explained by a record (no silent stops)", "IMPLEMENTED_UNVERIFIED",
           ["docs/OPERATIONAL_INCIDENTS.md", "docs/OPERATIONS.md"],
           "the city server started 2026-11-11 20:46 ET stopped about 23:25 ET without a stop record; cause not proven"),
        _i("operational", "OP6", "Offline test suite passes at the frozen operations code", "VERIFIED",
           ["tests/test_operations_boundary.py", "docs/DRY_RUN_ACCEPTANCE.md"],
           "a passing suite is a precondition, not a readiness claim"),
        # ------------------------------------------------ broker execution
        _x("EX1", "Persistent, append-only order and fill records; totals derived from the ledger only",
           ["trading/execution_lab/ledger.py", "docs/EXECUTION_LAB.md"], ["tests/test_execution_core.py"]),
        _x("EX2", "Unknown submission outcomes: never resubmitted; resolved only by lookup; entries blocked meanwhile",
           ["trading/execution_lab/lab.py"], ["tests/test_execution_core.py", "tests/test_paper_session_controls.py"]),
        _x("EX3", "Duplicate and out-of-order broker updates applied once", ["trading/execution_lab/ledger.py"],
           ["tests/test_execution_core.py", "tests/test_execution_lab.py"]),
        _x("EX4", "Partial fills, cancel/fill races and inactive bracket legs handled", ["trading/execution_lab/lab.py"],
           ["tests/test_execution_lab.py", "tests/test_execution_recovery.py"]),
        _x("EX5", "Kill switch checked at validation and again immediately before sending (fail closed)",
           ["docs/PAPER_MECHANICS_SESSION_PLAN.md"], ["tests/test_paper_session_controls.py"]),
        _x("EX7", "Session limits enforced: position, open orders, exposure, test loss; entry budget separate from reserved "
           "cleanup capacity (exits, protective stops, cancels)", ["trading/execution_lab/session_limits.py"],
           ["tests/test_session_limits.py"],
           OFF + "; unset values block entries; a breach records the emergency stop; retries beyond one exit per symbol "
           "are not reserved (sized by the owner's budgets, S1)",
           note="Added 2026-11-12. The VALUES are owner decision S1 (item EX11)."),
        _x("EX8", "Recovery after a genuinely fresh process restart", ["trading/execution_lab/crashdrill.py"],
           ["tests/test_execution_recovery.py", "tests/test_session_limits.py", "tests/test_paper_session.py"],
           OFF + "; 7 crash points through the fake broker and the same 7 through the order adapter over a simulated API"),
        _x("EX9", "Independent accounting and session reconciliation (orders, fills, positions, cash)",
           ["trading/execution_lab/lab.py"], ["tests/test_execution_core.py", "tests/test_paper_session_controls.py"],
           OFF + "; differences are recorded, never forced to balance"),
        _x("EX12", "Paper-only network transport (exact paper host, no redirects, write gate)",
           ["docs/PAPER_MECHANICS_SESSION_PLAN.md"], ["tests/test_paper_transport.py"],
           "built and tested OFFLINE 2026-11-12 (owner approval items 15-16); never connected to Alpaca"),
        _x("EX13", "Supervised session runner (authorization, plan hash, window, settings, account before every write)",
           ["docs/PAPER_MECHANICS_SESSION_PLAN.md"], ["tests/test_paper_session.py"],
           "built and tested OFFLINE 2026-11-12; never run; every write refused until the owner's settings and written "
           "authorization exist"),
        # ---- the controls completed 2026-11-16 (each was a BLOCKING ISSUE in docs/PAPER_TEST_DECISION_SHEET.md)
        _x("EX16", "Protective stop the approved percentage below the AVERAGE FILL PRICE (rounded down to the cent); "
           "partial-fill states handled explicitly; the stop distance bound to the written authorization",
           ["trading/execution_lab/lab.py", "docs/PAPER_MECHANICS_SESSION_PLAN.md"],
           ["tests/test_paper_controls_completion.py"],
           OFF + "; protected only when the entry is FILLED or CANCELLED after a partial fill and every filled share's "
           "execution is recorded; PARTIALLY_FILLED, CANCEL_PENDING, UNKNOWN or unproven fills are refused"),
        _x("EX17", "Entry cutoff (no new entry at or after the authorized HH:MM ET) with cleanup writes allowed until the "
           "window ends, within budgets and before expiry; time-zone conversion by the session date's rules",
           ["docs/PAPER_MECHANICS_SESSION_PLAN.md", "docs/PAPER_TEST_DECISION_SHEET.md"],
           ["tests/test_paper_controls_completion.py"],
           OFF + "; boundaries tested (one microsecond before and exactly at the cutoff), standard and daylight time"),
        _x("EX18", "Dry-run exclusion before EVERY paper write: no dry-run runner process, run record, decision or report "
           "for the session date; unreadable or ambiguous evidence refuses the write",
           ["docs/PAPER_MECHANICS_SESSION_PLAN.md", "docs/PAPER_TEST_DECISION_SHEET.md"],
           ["tests/test_paper_controls_completion.py"],
           OFF + "; outside the frozen operations code (reads its snapshot only, through the owner-run launcher)"),
        _x("EX19", "Quote validation: the newest quote (latest-quote endpoint), complete, bid below ask, not future-dated, "
           "at most the authorized age on the broker's clock; rechecked immediately before each priced write",
           ["docs/PAPER_MECHANICS_SESSION_PLAN.md", "docs/PAPER_TEST_DECISION_SHEET.md"],
           ["tests/test_paper_controls_completion.py"],
           OFF + "; the quote is IEX only (one exchange), not the consolidated best quote; how the paper simulator "
           "fills against it is unverified"),
        _x("EX20", "Halted, expired and restarted sessions keep read-only observation and reconciliation running until "
           "flat is verified or the owner stops it, and never send an unauthorized write",
           ["docs/PAPER_MECHANICS_SESSION_PLAN.md"], ["tests/test_paper_controls_completion.py", "tests/test_paper_session.py"],
           OFF + "; the report states why observation ended (resolved, owner Ctrl+C, or a test bound)"),
        _i("execution", "EX14", "Documented broker behaviours confirmed at the paper broker (acknowledgement, lookup by client "
           "order id, cancel confirmation, fill reporting)", "MISSING", ["docs/PAPER_MECHANICS_SESSION_PLAN.md"],
           "only the supervised paper test can establish these; it has not run", "S6"),
        _i("execution", "EX15", "Real-world fill quality and slippage", "MISSING", ["docs/READINESS_CHECKLIST.md"],
           "paper fills test order handling and simulated execution; they cannot establish real-world slippage"),
        # ------------------------------------------------ strategy performance
        _i("strategy", "ST2", "Development-period evidence of an edge after stress costs", "MISSING",
           ["research/FAILURE_COMPARISON_001_002.md", "research/001_intraday_momentum/STATUS.json",
            "research/002_opening_range_breakout/STATUS.json"],
           "experiments 001 and 002 failed their predeclared rules; pre-holiday rejected; H4 not supported"),
        _i("strategy", "ST3", "Held-out validation and final evaluation", "MISSING", ["research/EXPLORATION_LOG.md"],
           "validation and final data never retrieved; nothing has earned them"),
        _i("strategy", "ST4", "Measured execution costs (quoted spread) at the times a strategy would trade", "MISSING",
           ["research/FAILURE_COMPARISON_001_002.md", "feasibility/execution_data/ALPACA_SUPPORT_REQUEST_DRAFT.md"],
           "opening-minute pilot only; quote semantics unanswered; slippage needs real-money fills"),
        _i("strategy", "ST5", "Shadow observation of an approved strategy (Milestone 2)", "MISSING",
           ["docs/AUTO_TRADING_ROADMAP.md"], "needs an approved strategy and Milestone 1 acceptance"),
        _i("strategy", "ST6", "Choice of the next research hypothesis and its locked specification", "OWNER_DECISION",
           ["research/candidates/HYPOTHESES_2026-11-12.md"], "proposed only; nothing evaluated", "R3"),
        # ------------------------------------------------ owner authorization
        _i("authorization", "AU3", "Approval of a strategy for paper or live use", "OWNER_DECISION",
           ["config/approved_strategies.json"], "none approved", "R3"),
        _i("authorization", "AU4", "Approval to build the paper network transport and session runner (no orders)",
           "VERIFIED", ["docs/PAPER_MECHANICS_SESSION_PLAN.md"],
           "approved 2026-11-12 (items 15-16): build and offline test only; no connection, no orders"),
        # ------------------------------------------------ live-release boundary
        _i("live", "LV1", "Live trading technically unavailable (paper and data hosts only; read-only client)", "VERIFIED",
           ["trading/alpaca_client.py", "tests/test_alpaca_client.py", "tests/test_safety.py"],
           "allowlist and GET-only client enforced by tests; this milestone keeps it so"),
        _i("live", "LV2", "Separately verified live account and environment identity", "MISSING",
           ["docs/RELEASE_CHECKLIST.md"], "out of scope in this milestone"),
        _i("live", "LV3", "Owner-set live limits (separate from the paper-test limits)", "OWNER_DECISION",
           ["docs/RELEASE_CHECKLIST.md"], "not requested yet", "L1"),
        _i("live", "LV4", "Written live-trading authorization", "OWNER_DECISION", ["docs/RELEASE_CHECKLIST.md"],
           "not requested yet", "L2"),
        _i("live", "LV5", "Operational recovery proven for live use (stops, restarts, broker outage, manual takeover)",
           "MISSING", ["docs/RELEASE_CHECKLIST.md"], "paper-session evidence would be a prerequisite, not proof"),
        _i("live", "LV6", "Bounded initial deployment (size, duration, review points, rollback)", "MISSING",
           ["docs/RELEASE_CHECKLIST.md"], "to be written as its own proposal"),
    ]


def _dynamic() -> list[dict]:
    """Items whose status comes from records. Reuses the paper-test readiness reader (execution_readiness)."""
    from trading.dashboard import execution_readiness as R
    from trading.execution_lab.intents import approved_strategies
    from trading.execution_lab.policy import APPROVED
    from trading.execution_lab.session_limits import APPROVED_LIMITS
    rd = {i["id"]: i for i in R.collect()["items"]}
    out = []
    dr = rd.get("dry_run", {})
    out.append(_i("operational", "OP1", "Milestone 1: five consecutive PASS dry-run sessions on one committed fingerprint",
                  "VERIFIED" if dr.get("status") == "MET" else "IMPLEMENTED_UNVERIFIED",
                  ["docs/DRY_RUN_ACCEPTANCE.md", "PROGRESS.md"],
                  f"{dr.get('status', 'UNKNOWN')}: {dr.get('evidence', 'unreadable')}. A non-PASS session resets the "
                  "streak under the existing rules. The authoritative count is `python -m trading.operations acceptance` "
                  "in a normal PowerShell window."))
    acc = rd.get("account", {})
    out.append(_x("EX6", "Intended-account verification before every entry (paper host, confirmed account, ACTIVE, "
                  "unblocked)", ["trading/execution_lab/intended_account.py", "config/intended_paper_account.json"],
                  ["tests/test_paper_session_controls.py"]))
    out.append(_i("authorization", "AU1", "Intended paper account confirmed by the owner",
                  "VERIFIED" if acc.get("status") == "MET" else "OWNER_DECISION",
                  ["config/intended_paper_account.json"], acc.get("evidence", "unreadable"),
                  None if acc.get("status") == "MET" else "S2"))
    unset = [r for r in APPROVED.table() if r["status"] == "UNSET"]
    out.append(_i("execution", "EX10", "Execution-policy values (order type, time in force, protection, unknown and cancel "
                  "escalation, emergency exposure action)", "OWNER_DECISION" if unset else "TESTED_OFFLINE",
                  ["docs/EXECUTION_POLICY_DECISIONS.md", "docs/PAPER_TEST_DECISION_SHEET.md", "trading/execution_lab/policy.py"],
                  (f"{len(unset)} of {len(APPROVED.table())} fields UNSET; each unset field blocks the action it governs"
                   if unset else f"all {len(APPROVED.table())} fields recorded in code ({APPROVED.label}); they permit "
                   "nothing without the written authorization"),
                  "A1-A6" if unset else None))
    lim_unset = APPROVED_LIMITS.missing()
    out.append(_i("execution", "EX11", "Session-limit values for the paper test (position, open orders, exposure, test loss, "
                  "reserved cleanup orders and cancels)", "OWNER_DECISION" if lim_unset else "TESTED_OFFLINE",
                  ["docs/PAPER_TEST_DECISION_SHEET.md", "trading/execution_lab/session_limits.py"],
                  (f"{len(lim_unset)} values UNSET; unset blocks every entry" if lim_unset else
                   f"all values recorded in code ({APPROVED_LIMITS.label}); they permit nothing without the written "
                   "authorization"), "S1" if lim_unset else None))
    auth = rd.get("authorization", {})
    # Never VERIFIED here: a file that exists is not a valid authorization, and the dashboard cannot validate it.
    out.append(_i("authorization", "AU2", "Written authorization for the supervised paper-order test",
                  "OWNER_DECISION", ["docs/PAPER_MECHANICS_SESSION_PLAN.md"], auth.get("evidence", "unreadable") +
                  "; only the owner writes config/paper_order_test_authorization.json", "S6"))
    strategies = approved_strategies()
    out.append(_i("strategy", "ST1", "An approved active strategy", "VERIFIED" if strategies else "MISSING",
                  ["config/approved_strategies.json"],
                  "NO APPROVED ACTIVE STRATEGY" if not strategies else f"{len(strategies)} approved (see the file)"))
    return out


def collect() -> dict:
    items = _static()
    try:
        items += _dynamic()
    except Exception as exc:                 # unreadable records are never VERIFIED
        items.append(_i("operational", "RECORDS", "Records needed for record-based statuses", "MISSING", ["PROGRESS.md"],
                        f"unreadable: {type(exc).__name__}"))
    try:
        authorized = _authorized_stage()
    except Exception as exc:
        authorized = f"NO: records unreadable ({type(exc).__name__})"
    for i in items:
        if "stages" in i:
            i["stages"]["authorized"] = authorized
    order = {c[0]: n for n, c in enumerate(CATEGORIES)}
    # natural order within a category (EX2 before EX10)
    items.sort(key=lambda i: (order[i["category"]], i["id"].rstrip("0123456789"), int("0" + i["id"][len(i["id"].rstrip("0123456789")):])))
    cats = []
    for cid, name, question in CATEGORIES:
        its = [i for i in items if i["category"] == cid]
        counts = {s: sum(1 for i in its if i["status"] == s) for s in LABELS}
        cats.append({"id": cid, "name": name, "question": question, "counts": counts,
                     "verdict": "MET" if counts["VERIFIED"] == len(its) else "NOT MET", "items": its})
    return {"label": "RELEASE CHECKLIST · evidence-backed · read-only · approves nothing",
            "release": "NOT A RELEASE CANDIDATE: every category must be MET on its own, and live trading stays "
                       "technically unavailable in this milestone",
            "independence": "Categories are judged separately. Passing one never implies another passes.",
            "strategy": next(i for i in items if i["id"] == "ST1")["scope"] if any(i["id"] == "ST1" for i in items)
            else "UNKNOWN",
            "statuses": LABELS, "categories": cats, "doc": "docs/RELEASE_CHECKLIST.md"}


def evidence_paths() -> set[str]:
    return {p for i in _static() for p in i["evidence"]} | {
        "docs/DRY_RUN_ACCEPTANCE.md", "PROGRESS.md", "trading/execution_lab/intended_account.py",
        "tests/test_paper_session_controls.py", "config/intended_paper_account.json", "docs/EXECUTION_POLICY_DECISIONS.md",
        "docs/PAPER_TEST_DECISION_SHEET.md", "trading/execution_lab/policy.py", "docs/PAPER_MECHANICS_SESSION_PLAN.md",
        "trading/execution_lab/session_limits.py", "config/approved_strategies.json", "docs/RELEASE_CHECKLIST.md",
        "tests/test_paper_controls_completion.py"}


def read_evidence(rel: str) -> tuple[int, str]:
    """Plain text of one evidence file named by the checklist (an allowlist; nothing else is served)."""
    if rel not in evidence_paths():
        return 404, "not an evidence file of the release checklist"
    p = (ROOT / rel).resolve()
    if ROOT not in p.parents or not p.is_file():
        return 404, "missing"
    return 200, p.read_text(encoding="utf-8", errors="replace")
