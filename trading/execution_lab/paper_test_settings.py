"""Runner settings for the supervised paper-mechanics test (approval-sheet item 17) and where its records live.

Moved here unchanged from the session runner on 2026-11-18 so that read-only views can show the effective settings
without importing any order code. The values are the owner's recorded choices (docs/PAPER_TEST_DECISION_SHEET.md);
they permit nothing by themselves: every paper write still needs the written authorization (whose values must equal
these), Milestone 1 acceptance, the dry-run exclusion and the order-submission flags.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path

# The supervised session's ledgers: %LOCALAPPDATA%\TradingProject\paper_mechanics\<session date>.sqlite
RECORDS_SUBDIR = "paper_mechanics"

# field -> (source in docs/PAPER_TEST_DECISION_SHEET.md, plain-language meaning)
SOURCES = {
    "symbol": ("group 1, 2026-11-12", "the only instrument the scripted test may trade"),
    "limit_price_bound_pct": ("script parameters, 2026-11-12", "how far through the quote a marketable limit may be priced"),
    "resting_offset_pct": ("script parameters, 2026-11-12", "how far below the bid the first (resting) buy is placed"),
    "stop_distance_pct": ("group 3, 2026-11-12", "protective stop distance below the average fill price"),
    "fill_wait_seconds": ("script parameters, 2026-11-12", "how long to wait for a marketable order to fill"),
    "entry_cutoff_et": ("group 5, 2026-11-12", "no new entry at or after this time (America/New_York)"),
    "max_quote_age_seconds": ("recorded 2026-11-13 02:46:17 UTC", "oldest quote (broker clock) that may price an order"),
}


@dataclass(frozen=True)
class TestSettings:
    """Owner choices for the scripted session that are not policy or session-limit fields (default: all UNSET).
    APPROVED_SETTINGS below holds the owner's recorded choices (approval-sheet item 17)."""
    symbol: str | None = None
    limit_price_bound_pct: float | None = None     # how far through the quote a marketable limit may be priced
    resting_offset_pct: float | None = None        # how far below the quote the deliberately unfillable buy rests
    stop_distance_pct: float | None = None         # protective stop distance below the AVERAGE FILL PRICE
    fill_wait_seconds: float | None = None         # how long to wait for a marketable order to fill
    entry_cutoff_et: str | None = None             # HH:MM America/New_York: no new entry at or after it
    max_quote_age_seconds: float | None = None     # a quote older than this (broker clock) may not price an order
    label: str = "UNSET"

    def missing(self) -> list[str]:
        return [f.name for f in fields(self) if f.name != "label" and getattr(self, f.name) is None]

    def table(self) -> list[dict]:
        return [{"field": k, "source": s, "meaning": m, "value": getattr(self, k),
                 "status": "UNSET" if getattr(self, k) is None else self.label} for k, (s, m) in SOURCES.items()]


# Owner choices recorded in docs/PAPER_TEST_DECISION_SHEET.md (item 17).
APPROVED_SETTINGS = TestSettings(
    symbol="SPY",                     # group 1, 2026-11-12
    limit_price_bound_pct=0.10,       # script parameters, 2026-11-12: buy limit = ask x 1.001, exit = bid x 0.999
    resting_offset_pct=5.0,           # script parameters, 2026-11-12: the first buy rests about 5% below the bid
    stop_distance_pct=1.0,            # group 3, 2026-11-12: 1% below the average fill price
    fill_wait_seconds=10.0,           # script parameters, 2026-11-12
    entry_cutoff_et="11:15",          # group 5, 2026-11-12: no new entry from 11:15 ET; cleanup until 11:30
    max_quote_age_seconds=5.0,        # recorded 2026-11-13 02:46:17 UTC (owner confirmation; see the sheet)
    label="APPROVED (owner, recorded 2026-11-12/13; item 17)")


def records_dir() -> Path | None:
    """The session ledgers' folder, or None when LOCALAPPDATA is not set. Read-only callers never create it."""
    base = os.getenv("LOCALAPPDATA")
    return Path(base) / "TradingProject" / RECORDS_SUBDIR if base else None
