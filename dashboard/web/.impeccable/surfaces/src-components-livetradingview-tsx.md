---
version: 1
slug: "src-components-livetradingview-tsx"
primary_target: "src/components/LiveTradingView.tsx"
related_targets: ["src/components/TradingDesk.tsx","src/components/SignalWell.tsx"]
---

# Live trading & journal (surface brief)

Scope: the Live Trading view (TradingDesk at top, then order ticket, journal, runner panels). Mode: Operate.
Audience: the owner, a beginner, at a laptop or phone in the evening and during US hours, checking whether BTC is near a UT Bot flip and what the records say.
Job: read freshness, the newest local signal, the well's pressure, the honest P&L by source, positions, and the activity trail; plan manual orders below. Nothing is sent from here.
Constraints: read-only, order submission disabled, LIVE/PAPER/REPLAY never mixed, honest empty states, monospace numbers, near-black navy (pinned by owner 2026-12-11).
Memorable moment: the Signal Well as long-exposure star trails spiralling into the stop.

## Direction contract

THESIS: The desk as a night of observing: the market is the sky, the UT Bot stop is the pole, every signal a logged transit. Refuses the exchange-terminal arrangement of boxed panels and neon.
OWN-WORLD: Plate navy #060a14 ground, #0a1122 plate, hairline #18223c rules instead of card boxes, chalk #e8ecf4 ink, muted #8a96b2, red-flashlight amber #ff9466 for annotations, selection and focus only, teal #2dd4bf BUY and red #f87171 SELL with a word always beside them. Geist for text, Geist Mono for every figure. Stars appear only inside the well.
STORY: The visitor sees in one line whether candles are fresh and what the well says, reads the net figure per source with its proof beside it, clicks a log entry to find its candle, and plans orders below knowing nothing is sent.
FIRST VIEWPORT: Top line (title, BTC/USD 5m, UT Bot · Local, freshness, orders disabled); a full-width amber next-decision band; a ruled three-column plate headline (LIVE / PAPER / REPLAY) with the period selector at its right; then the wide chart with the observing log on its right.
FORM: Night Observatory, list position 4 of 7 (assigned), seed:2ebf2899e61ee235.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
