---
name: Strategy City · Live Trading (Night Observatory)
description: A surface-scoped night-observing world for the Live Trading & journal view; the rest of the app keeps its graphite theme.
colors:
  plate-navy: "#060a14"
  plate-sunk: "#040710"
  plate: "#0a1122"
  plate-raised: "#0d1528"
  plate-high: "#121c33"
  hairline: "#18223c"
  hairline-strong: "#24304f"
  chalk: "#e8ecf4"
  chalk-dim: "#b9c2d6"
  muted: "#8a96b2"
  flashlight-amber: "#ff9466"
  amber-ink: "#2a1205"
  buy-teal: "#2dd4bf"
  sell-red: "#f87171"
  warn-gold: "#ffb547"
  fill-periwinkle: "#9fb4e8"
typography:
  display:
    fontFamily: "Obs Mono, Cascadia Mono, Consolas, ui-monospace, monospace"
    fontSize: "clamp(36px, 4.4vw, 68px)"
    fontWeight: 600
    lineHeight: 1.05
    letterSpacing: "-0.035em"
    fontFeature: "tnum"
  headline:
    fontFamily: "Obs Sans, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontWeight: 600
    letterSpacing: "-0.02em"
  reading:
    fontFamily: "Obs Mono, Cascadia Mono, Consolas, ui-monospace, monospace"
    fontSize: "22px"
    fontWeight: 600
    fontFeature: "tnum"
  title:
    fontFamily: "Obs Sans, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 600
    letterSpacing: "0"
  body-lead:
    fontFamily: "Obs Sans, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
  body:
    fontFamily: "Obs Sans, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 400
  figure:
    fontFamily: "Obs Mono, Cascadia Mono, Consolas, ui-monospace, monospace"
    fontSize: "13px"
    fontWeight: 400
    fontFeature: "tnum"
  label:
    fontFamily: "Obs Mono, Cascadia Mono, Consolas, ui-monospace, monospace"
    fontSize: "11px"
    fontWeight: 600
    letterSpacing: "0.08em"
rounded:
  none: "0px"
  tag: "5px"
  sm: "6px"
  md: "8px"
  pill: "999px"
spacing:
  xs: "6px"
  sm: "10px"
  md: "16px"
  lg: "20px"
  xl: "28px"
components:
  section-plate:
    backgroundColor: "transparent"
    textColor: "{colors.chalk}"
    rounded: "{rounded.none}"
    padding: "16px 0"
  decision-band:
    backgroundColor: "{colors.plate}"
    textColor: "{colors.chalk-dim}"
    typography: "{typography.body-lead}"
    padding: "11px 20px"
  source-tag:
    backgroundColor: "{colors.plate-high}"
    textColor: "{colors.chalk}"
    typography: "{typography.label}"
    rounded: "{rounded.tag}"
    padding: "2px 7px"
  chip:
    backgroundColor: "transparent"
    textColor: "{colors.chalk-dim}"
    rounded: "{rounded.pill}"
    padding: "3px 9px"
  period-toggle:
    backgroundColor: "{colors.plate-sunk}"
    textColor: "{colors.muted}"
    rounded: "{rounded.pill}"
    padding: "3px"
  period-toggle-on:
    backgroundColor: "{colors.chalk}"
    textColor: "{colors.plate-navy}"
    rounded: "{rounded.pill}"
    padding: "5px 14px"
  signal-row:
    backgroundColor: "transparent"
    textColor: "{colors.chalk}"
    rounded: "{rounded.none}"
    padding: "10px 16px"
  signal-row-hover:
    backgroundColor: "{colors.plate-raised}"
  well-callout:
    backgroundColor: "rgba(4, 7, 16, 0.84)"
    textColor: "{colors.chalk-dim}"
    rounded: "{rounded.md}"
    padding: "10px 12px"
  button-primary:
    backgroundColor: "{colors.flashlight-amber}"
    textColor: "{colors.amber-ink}"
    rounded: "{rounded.sm}"
    padding: "6px 12px"
    height: "32px"
---

# Design System: Strategy City · Live Trading (Night Observatory)

## Overview

**Creative North Star: "The Night Observatory"**

**Scope.** This is a surface-scoped world, not a whole-app replacement. It applies only inside the `.obs` class, which `LiveTradingView.tsx` puts on the Live Trading & journal view when real records are shown (the demo variant renders without `.obs` and so keeps the graphite look). Every token here is declared on `.obs` in `src/components/TradingDesk.css` and overrides the same-named custom properties of the incumbent graphite theme in `src/theme.css` only inside that scope. The rest of Strategy City (city, research desk, studio, other views) keeps graphite. Do not lift these tokens onto `:root`.

The desk reads as a night of observing: the market is the sky, the UT Bot stop is the pole, each signal a logged transit. Content sits directly on a near-black navy plate and is divided by hairline rules, not boxed into cards. Ink is chalk-white, annotations and the observer's attention are marked in a red-flashlight amber, and the only stars on the page live inside the Signal Well, a canvas of long-exposure trails spiralling toward the stop. Density is high and quiet: small sans text, every figure in a tabular mono, one large mono headline figure per source.

The world rejects the exchange-terminal arrangement of boxed panels and neon. Direction is carried by words and signs, not by colour alone.

**Key Characteristics:**
- Near-black navy plate with hairline rules instead of card boxes.
- Chalk ink; amber marks attention (selection, focus, active marker, the decision band).
- Teal and red belong to BUY and SELL, always beside the word.
- Geist (as "Obs Sans") for text, Geist Mono (as "Obs Mono") for every figure, tabular numerals.
- Stars, glow and particles only inside the Signal Well.
- One authored motion: a newly observed signal glows in; statistics never animate.

## Colors

A cold, almost colourless night with one warm light source and two reserved side colours.

### Primary
- **Red-Flashlight Amber** (flashlight-amber): the observer's light. Focus outlines (2px, 2px offset), text selection (at 32% alpha), caret, the selected chart marker and ring, the selected signal row's inset ring (55% alpha) and wash (8%), the decision band's emphasis and meter, the "live" well indicator, the well's stop ring, decision-kind log entries, working-order and in-position state pills.
- **Ember Ink** (amber-ink): text on an amber fill (the inherited primary button).

### Secondary
- **BUY Teal** (buy-teal): BUY side badges, buy markers and up-candles, the well's buy glow.
- **SELL Red** (sell-red): SELL side badges, sell markers and down-candles, error-kind log entries, the well's sell glow.

### Tertiary
- **Stale Gold** (warn-gold): stale-data band and stale freshness indicator only.
- **Fill Periwinkle** (fill-periwinkle): recorded fills on the chart and signal-kind log entries; also the PAPER tag tint.

### Neutral
- **Plate Navy** (plate-navy): page ground; also painted onto `.shell-main` when it contains `.obs`.
- **Sunk Plate** (plate-sunk): period-toggle track, raw record blocks.
- **Observing Plate** (plate): the neutral decision band.
- **Raised Plate** (plate-raised): row hover in the signal feed and activity log.
- **High Plate** (plate-high): default source tag, inline code.
- **Hairline Rule** (hairline): every section, column and row divider.
- **Strong Hairline** (hairline-strong): the desk's outer top and bottom rules, chip and pill outlines, meter track, scrollbar thumb.
- **Chalk Ink** (chalk): primary text and all headline figures.
- **Dim Chalk** (chalk-dim): secondary text, sub-lines, band copy.
- **Night Grey** (muted): labels, axis text, captions, empty states.

### Named Rules
**The Flashlight Rule.** Amber marks where the observer is looking: focus, selection, the active marker and the current decision. It is never a fill for a large area except the decision band's tint (7% warm, 16% hot).

**The Worded Side Rule.** Teal means BUY and red means SELL, and each appears with its word or on its own marker. Profit and loss figures stay chalk; the sign carries direction.

**The Separate Sources Rule.** LIVE, PAPER and REPLAY each carry their own tag tint (LIVE red-pink on 12% red, PAPER periwinkle on 12% periwinkle, REPLAY violet on 12% violet) and are never merged into one figure.

Known drift, not precedent: freshness "ok", the FLAT state pill and order-kind log entries currently use BUY teal, which blurs the Worded Side Rule. New work should not copy these uses.

## Typography

**Display / Figure Font:** Obs Mono (self-hosted Geist Mono, with Cascadia Mono, Consolas fallback)
**Body Font:** Obs Sans (self-hosted Geist, with Segoe UI Variable Text, Segoe UI fallback)

**Character:** A neutral grotesque for words and a tabular mono for every number, so columns of prices, times and P&L align like an observing log.

### Hierarchy
- **Display** (600, clamp(36px, 4.4vw, 68px), 1.05, -0.035em, mono): the one net figure per source in the plate headline. Empty state drops to 500 at clamp(22px, 2vw, 28px) in Night Grey.
- **Headline** (600, -0.02em): the page title.
- **Reading** (600, 22px, mono; 17px under 900px): the well's live readouts; amber when hot.
- **Title** (600, 13px, no case change): section headings, followed inline by a Night Grey 12px qualifier.
- **Body lead** (400, 14px): the decision band sentence.
- **Body** (400, 12px): status line, sub-lines, tables, captions, footnote.
- **Figure** (400, 13px, mono, tabular): key-value values, prices, times in rows.
- **Label** (600, 11px, mono, 0.08em): source tags; log event kinds use 10.5px uppercase at 0.06em.

### Named Rules
**The Mono Figures Rule.** Every number, input, time, table cell and definition value inside `.obs` is set in Obs Mono with tabular numerals. Free-text areas stay in Obs Sans.

## Layout

The desk is a single column of full-width ruled bands, top to bottom: top line, decision band, three-column plate headline, chart with a 340px signal feed on its right, a well/positions row split 1.7 : 1, the activity log, and a footnote. Columns are separated by vertical hairlines with a 20px gutter; the first column has no left padding and the last no right padding, so text aligns to the plate edge. The three headline columns share a five-row subgrid so tags, figures, sub-lines and key-value rows line up across sources.

Rhythm: 16px section padding, 20px column gutters, 10-14px internal gaps, 6-8px between inline items, 28px for empty states.

Responsive: at 1100px the activity log drops its source column. At 900px every split collapses to one column (vertical rules become top rules), the headline columns stack, the well shortens from 440px to 340px, and order changes so chart and feed come before the P&L on phones.

## Elevation & Depth

Flat. Sections have no fill, no shadow and no radius; depth comes from tonal steps of the navy plate (sunk, plate, raised, high) and from hairline rules. The only depth effects are overlays inside the Signal Well, which sit on translucent sunk navy (78-84% alpha) over the canvas, and the well itself, a radial gradient from #0b1430 to #04070f.

### Shadow Vocabulary
- **Attention ring** (`box-shadow: inset 0 0 0 1px rgba(255, 148, 102, 0.55)`): the selected signal row.

### Named Rules
**The Hairline Plate Rule.** Sections sit on the plate and are divided by 1px rules. Bordered, rounded boxes are reserved for overlays inside the well and the expanded raw record.

**The Stars-in-the-Well Rule.** Starfield, trails and additive glow exist only on the Signal Well canvas.

## Shapes

Square by default: sections, rows and the well are 0 radius. Small rounding marks discrete objects: 5px source tags, 4px side badges, 6px inherited buttons, inputs and well tags, 8px well callout and raw record. Fully round pills (999px) for chips, the period toggle and state pills. Chart marks are thin strokes: 1.2px ticks, 1.6px marker rings, a dotted 1.5/3.5 stop line in 55% chalk.

## Components

### Buttons
- **Shape:** inherited from graphite, gently rounded (6px), 32px minimum height.
- **Primary:** amber fill with Ember Ink text, weight 650.
- **Hover / Focus:** focus is the 2px amber outline at 2px offset. Pressed buttons shift 1px down, except list-row buttons, which never move.
- **Row buttons:** signal rows and log rows are full-width buttons with no fill, a top hairline and 0 radius; hover lifts to Raised Plate.

### Chips
- **Style:** transparent, Strong Hairline outline, pill, 12px mono in Dim Chalk (symbol and timeframe, signal source, "orders disabled").
- **State pills:** 11px mono 600, pill, outline tinted by state: amber for working order or in position, grey for no record or unconfirmed.

### Period toggle
- **Style:** pill track on Sunk Plate with a Strong Hairline outline; options are 12px Obs Sans 500 in Night Grey.
- **State:** the selected option is a chalk pill with navy text, weight 600. Hover only brightens text.

### Decision band
A full-width ruled strip with one sentence of what the well says now, a 120×4px meter and bold mono figures. Neutral on Observing Plate with a grey meter; warm at 7% amber with peach text; hot at 16% amber; stale at 8% gold with gold text.

### Plate headline (source columns)
Three ruled columns, one per source, each with a source tag, a Night Grey qualifier, the display figure, a sub-line, a one-line mono proof that truncates with an ellipsis, and a four-up key-value row under a hairline.

### Signal feed
A 340px ruled column of row buttons: a 48px side badge (BUY or SELL in 11px mono 700, tinted at 10%), time, price, stop and decision. The selected row takes the amber wash and attention ring.

### Signal Well (signature)
A 440px canvas of long-exposure star trails spiralling toward the stop, with a dark hole glowing in the current side's colour inside an amber stop ring. Readouts float top left, tags top right, and a callout bottom left whose mono link jumps to the last signal's candle. Trails lengthen as pressure rises.

### Activity log
Dense rows in a four-column grid (time, kind, source, text): 12px, 7px vertical padding, darker row rules. Kind is uppercase mono coloured by kind. Selecting a row expands a raw record on Sunk Plate.

### Motion
One authored motion: a new signal row glows in from 28% amber over 2.6s on `cubic-bezier(.16, 1, .3, 1)`, and its chart marker pulses four times. Both switch off under `prefers-reduced-motion`. Statistics never animate.

## Do's and Don'ts

### Do:
- **Do** scope every rule and token under `.obs`; the rest of the app stays graphite.
- **Do** divide sections with 1px Hairline Rule borders on the bare plate.
- **Do** set every figure in Obs Mono with tabular numerals.
- **Do** colour realized P&L green (#4ade80) for profit and red (SELL red) for losses; zero stays chalk. Owner decision, 2026-12-11.
- **Do** pair BUY Teal and SELL Red with the word or the side's own marker.
- **Do** keep amber for attention: focus, selection, the active marker, the current decision.
- **Do** give LIVE, PAPER and REPLAY their own tags and never merge them.
- **Do** honour `prefers-reduced-motion` for every authored motion.

### Don't:
- **Don't** wrap sections in filled, shadowed or rounded card boxes.
- **Don't** put stars, particles or glow anywhere outside the Signal Well.
- **Don't** colour profit teal or loss red.
- **Don't** animate statistics or headline figures.
- **Don't** apply the Night Observatory tokens to `:root` or to other views.

## Owner revision, 2026-12-12

The owner asked for the page to look like the reference recording. This overrides the hairline-plate rule above:
- framed terminal panels (`.td-panel`): glowing dot, uppercase mono title, muted subtitle, right badge, footer meta;
- grid: Wallet | Price, Signal well | Signal ladder, Positions | Activity log;
- the well draws short white dashes turning violet then pink, with tag lines to the price dot, the stop (hole) and the rim (ATR);
- the Wallet has a source x period net matrix; the ladder shows the price move after each signal (not a trade result);
- P&L is green for profit and red for losses.
