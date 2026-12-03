import { useMemo, useState } from "react";
import { useLiveJson } from "../useLiveJson";
import { etTime } from "./Overview";

// Market Intelligence > Macro Event Replay (trading/dashboard/market_intel.py via /api/market-intel).
// HISTORICAL REPLAY of stored bars only: local files, read-only, no network, no signals. Missing minutes are drawn
// as gaps, never filled. Feed and adjustment are printed from each series' provenance. Blank values stay blank.

type Coverage = { status: string; reason: string | null; feed_label: string; adjustment: string | null;
  retrieved_utc: string | null; present: number | null; expected: number | null };
interface Ev {
  id: string; release: string; agency: string | null; scheduled_et: string; release_utc: string; utc_offset: string;
  status: string; original_scheduled_et: string | null; original_utc: string | null; source_url: string; source_check: string | null;
  forecast: unknown; actual: unknown; previous: unknown; note: string | null;
  coverage?: Record<string, Coverage[]>; data_retrieved_utc?: string[];
}
interface Bar { t: string; o: number; h: number; l: number; c: number; v: number; phase: string }
interface Series {
  symbol: string; manifest: string | null; requested_feed: string | null; actual_feed: string | null; feed_label: string;
  adjustment: string | null; source: string | null; retrieved_utc: string | null; bar_source: string | null;
  status: string; reason: string | null; first_available_bar_utc?: string | null; last_available_bar_utc?: string | null;
  period?: string | null; window_start_utc?: string; window_end_utc?: string; gap_minutes?: number;
  coverage?: { expected_minutes: number; present_minutes: number; missing_minutes: number;
    missing_ranges: { from_utc: string; to_utc: string; minutes: number }[]; minutes_by_phase: Record<string, number>;
    first_bar_in_window_utc: string | null; last_bar_in_window_utc: string | null; next_bar_after_window_utc: string | null };
  session?: { date: string; open_utc: string; close_utc: string; early_close: boolean; manifest_usable: boolean | null } | null;
  release_phase?: string; reference?: { bar_utc: string; close: number } | null;
  recorded_changes?: { after_min: number; bar_utc: string; close: number | null; change: number | null; change_pct: number | null; note: string | null }[];
  post_release_30min?: { high: number; low: number; volume: number; bars: number } | null;
  spread?: { available: boolean; reason?: string; median?: number; min?: number; max?: number; minutes?: number };
  bars?: Bar[];
}
interface Payload {
  label: string; mode: string; generated_utc: string; window: { before_min: number; after_min: number; offsets_min: number[] };
  replay_periods: string[]; boundary: string; error: string | null;
  calendar: { path: string; label: string | null; fixture: boolean | null; verified_against_source: boolean | null; errors: string[] };
  symbols: { symbol: string; stored: boolean; series: { manifest: string | null; feed_label: string; adjustment: string | null;
    retrieved_utc: string | null; requested_start: string | null; requested_end: string | null }[] }[];
  events: Ev[];
  replay: { event: Ev; series: Record<string, Series[]> } | null;
}

const STATUS_COLOR: Record<string, string> = {
  COMPLETE: "#14b8a6", PARTIAL: "#eab308", "NO BARS IN WINDOW": "#f97316", "BEFORE DATA": "#a855f7",
  "AFTER DATA": "#a855f7", WITHHELD: "#64748b", "NO BARS": "#ef4444", UNREADABLE: "#ef4444", "NO LOCAL DATA": "#475569",
};
const hm = (ts: string) => new Date(ts).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hour12: false });
const blank = (v: unknown) => (v === null || v === undefined || v === "" ? "" : String(v));

function Pill({ s }: { s: string }) {
  return <span className="cd-pill" style={{ borderColor: STATUS_COLOR[s] ?? "#64748b", color: STATUS_COLOR[s] ?? "#cbd5e1" }}>{s}</span>;
}

export default function MarketIntelView() {
  const [eventId, setEventId] = useState<string | null>(() => new URLSearchParams(window.location.search).get("event"));
  const list = useLiveJson<Payload>("/api/market-intel", 0);
  const one = useLiveJson<Payload>(eventId ? `/api/market-intel?event=${encodeURIComponent(eventId)}` : null, 0);
  const data = list.data;

  if (list.error) return <p className={`panel ${list.error.includes("404") ? "warn" : "error"}`}>{list.error.includes("404")
    ? "This city server was started before the Market Intelligence endpoint existed. It appears after the server's next planned restart (normal PowerShell)."
    : `Could not load Market Intelligence: ${list.error}`}</p>;
  if (!data) return <p className="empty panel">Loading macro event list…</p>;

  return (
    <section className="mi" aria-label="Market Intelligence">
      <p className="mi-banner"><strong>HISTORICAL REPLAY</strong> · {data.label.replace(/^HISTORICAL REPLAY · /, "")}</p>
      <p className="small muted">{data.boundary} Window: {data.window.before_min} min before to {data.window.after_min} min after each release ·
        periods replayed: {data.replay_periods.join(", ")} only · built {etTime(data.generated_utc)}</p>

      <h3>Watchlist <span className="small muted">stored series per symbol · feed from provenance</span></h3>
      <div className="dt-tiles">
        {data.symbols.map((s) => (
          <div key={s.symbol} className="dt-tile" style={{ borderColor: s.stored ? "#14b8a6" : "#475569" }}>
            <div className="dt-tile-head"><strong>{s.symbol}</strong> <Pill s={s.stored ? `${s.series.length} SERIES` : "NO LOCAL DATA"} /></div>
            {s.series.length === 0 ? <p className="small muted">No 1-minute bars stored locally for {s.symbol}; nothing is fetched.</p>
              : s.series.map((x) => (
                <dl key={x.manifest ?? ""} className="small dt-dl">
                  <dt>Feed</dt><dd>{x.feed_label}</dd>
                  <dt>Adjustment</dt><dd>{x.adjustment ?? "not recorded"}</dd>
                  <dt>Requested</dt><dd>{x.requested_start ?? "?"} → {x.requested_end ?? "?"}</dd>
                  <dt>Retrieved</dt><dd>{etTime(x.retrieved_utc)}</dd>
                  <dt>Manifest</dt><dd><code>{x.manifest}</code></dd>
                </dl>))}
          </div>))}
      </div>

      <h3>Macro events <span className="small muted">calendar fixture · {data.events.length} releases</span></h3>
      <p className="small warn">{data.calendar.label}</p>
      {data.calendar.errors.length > 0 && <ul className="notes">{data.calendar.errors.map((e) => <li key={e} className="small warn">Calendar entry rejected: {e}</li>)}</ul>}
      <div className="scroll"><table className="q-table" aria-label="Macro events">
        <thead><tr><th>Scheduled (America/New_York)</th><th>Release</th><th>Status</th><th>Forecast</th><th>Actual</th><th>Previous</th>
          <th>Bar coverage in window</th><th>Data timestamp</th><th>Source</th></tr></thead>
        <tbody>{data.events.map((e) => (
          <tr key={e.id} className={eventId === e.id ? "sel" : ""}>
            <td className="small"><button type="button" className="cite" aria-pressed={eventId === e.id} onClick={() => setEventId(e.id)}>
              {e.scheduled_et.replace("T", " ")} ET</button><div className="muted">{e.utc_offset} · {e.release_utc}</div></td>
            <td className="small"><strong>{e.release}</strong><div className="muted">{e.agency}</div></td>
            <td className="small">{e.status === "rescheduled" ? <><Pill s="RESCHEDULED" /><div className="muted">originally {e.original_scheduled_et?.replace("T", " ")} ET</div></> : "as scheduled"}</td>
            <td className="small">{blank(e.forecast)}</td><td className="small">{blank(e.actual)}</td><td className="small">{blank(e.previous)}</td>
            <td className="small">{Object.entries(e.coverage ?? {}).map(([sym, cs]) => (
              <div key={sym}>{sym}: {cs.length === 0 ? <span className="muted">no local data</span> : cs.map((c, i) => (
                <span key={i}><Pill s={c.status} />{c.present !== null ? ` ${c.present}/${c.expected} min` : ""}</span>))}</div>))}</td>
            <td className="small">{(e.data_retrieved_utc ?? []).length ? (e.data_retrieved_utc ?? []).map((t) => <div key={t}>bars retrieved {etTime(t)}</div>) : <span className="muted">—</span>}</td>
            <td className="small"><a href={e.source_url} target="_blank" rel="noreferrer noopener">archived release</a>
              <div className="muted">{e.source_check ?? "not checked against the source"}</div></td>
          </tr>))}</tbody>
      </table></div>
      <p className="small muted">Forecast, actual and previous values are blank because none is stored locally; they are never estimated.</p>

      {eventId && <Replay p={one.data} error={one.error} onClose={() => setEventId(null)} />}
    </section>
  );
}

function Replay({ p, error, onClose }: { p: Payload | null; error: string | null; onClose: () => void }) {
  if (error) return <p className="warn">{error.includes("404") ? "Unknown event." : `Could not load the replay: ${error}`}</p>;
  if (!p?.replay) return <p className="empty">Loading replay…</p>;
  const { event: e, series } = p.replay;
  return (
    <div className="mi-replay" aria-label={`Replay of ${e.release}`}>
      <h3>Historical Replay · {e.release} <span className="small muted">{e.scheduled_et.replace("T", " ")} ET ({e.utc_offset})</span>
        {" "}<button type="button" className="small" onClick={onClose}>Close</button></h3>
      {e.status === "rescheduled" && <p className="small warn">Rescheduled: originally {e.original_scheduled_et?.replace("T", " ")} ET. Centred on the
        actual publication time.</p>}
      {e.note && <p className="small">{e.note}</p>}
      <dl className="small dt-dl">
        <dt>Forecast</dt><dd>{blank(e.forecast) || <span className="muted">blank (not stored)</span>}</dd>
        <dt>Actual</dt><dd>{blank(e.actual) || <span className="muted">blank (not stored)</span>}</dd>
        <dt>Previous</dt><dd>{blank(e.previous) || <span className="muted">blank (not stored)</span>}</dd>
        <dt>Source</dt><dd><a href={e.source_url} target="_blank" rel="noreferrer noopener">{e.source_url}</a>
          <div className="muted">{e.source_check ?? "not checked against the source"}</div></dd>
      </dl>
      {Object.entries(series).map(([sym, list]) => list.length === 0
        ? <div key={sym} className="mi-series"><h4>{sym} <Pill s="NO LOCAL DATA" /></h4><p className="small muted">No bars for {sym} are stored locally. Nothing is fetched or substituted.</p></div>
        : list.map((s, i) => <SeriesPanel key={`${sym}-${i}`} s={s} e={e} />))}
    </div>
  );
}

function SeriesPanel({ s, e }: { s: Series; e: Ev }) {
  const cov = s.coverage;
  return (
    <div className="mi-series">
      <h4>{s.symbol} <Pill s={s.status} /> <span className="small muted">feed: <strong>{s.feed_label}</strong> · adjustment: {s.adjustment ?? "not recorded"} ·
        bars from {s.bar_source} · retrieved {etTime(s.retrieved_utc)}</span></h4>
      {s.reason && <p className="small warn">{s.reason}</p>}
      {s.status === "BEFORE DATA" && <p className="small">First available bar: <strong>{etTime(s.first_available_bar_utc)}</strong> ({s.first_available_bar_utc}).
        Gap from the release: {Math.round((s.gap_minutes ?? 0) / 1440)} days.</p>}
      {s.bars !== undefined && cov && <>
        <MiniChart s={s} e={e} />
        <div className="mi-facts">
          <dl className="small dt-dl">
            <dt>Window</dt><dd>{etTime(s.window_start_utc)} → {hm(s.window_end_utc!)} ET</dd>
            <dt>Session</dt><dd>{s.session ? <>{s.session.date} · open {hm(s.session.open_utc)} · close {hm(s.session.close_utc)} ET{s.session.early_close ? " (early close)" : ""}
              {s.session.manifest_usable === false ? <span className="warn"> · manifest marks the session unusable</span> : null}</> : "no exchange session that day"}</dd>
            <dt>Release falls in</dt><dd>{s.release_phase}</dd>
            <dt>Coverage</dt><dd>{cov.present_minutes} of {cov.expected_minutes} minutes have a stored bar · {Object.entries(cov.minutes_by_phase).map(([k, v]) => `${v} ${k}`).join(", ")}</dd>
            <dt>Missing</dt><dd>{cov.missing_ranges.length === 0 ? "none" : cov.missing_ranges.map((r) => `${hm(r.from_utc)}–${hm(r.to_utc)} (${r.minutes} min)`).join(" · ")}</dd>
            {cov.next_bar_after_window_utc && <><dt>Next stored bar</dt><dd>{etTime(cov.next_bar_after_window_utc)}</dd></>}
            <dt>Spread</dt><dd>{s.spread?.available ? `median ${s.spread.median} · range ${s.spread.min}–${s.spread.max} over ${s.spread.minutes} min` : (s.spread?.reason ?? "not available")}</dd>
          </dl>
          <div>
            <p className="small"><strong>Recorded price movement</strong> <span className="muted">(descriptive; from stored bars; not a result)</span></p>
            <p className="small">Reference: {s.reference ? <>close {s.reference.close} of the bar ending {hm(new Date(Date.parse(s.reference.bar_utc) + 60_000).toISOString())} ET</> : <span className="muted">no bar before the release in the window</span>}</p>
            <table className="q-table" aria-label={`${s.symbol} recorded changes`}>
              <thead><tr><th>After release</th><th>Close</th><th>Change</th><th>Change %</th></tr></thead>
              <tbody>{(s.recorded_changes ?? []).map((c) => (
                <tr key={c.after_min}><td>+{c.after_min} min</td>
                  {c.close === null ? <td colSpan={3} className="muted">{c.note}</td> : <>
                    <td>{c.close}</td><td>{c.change ?? <span className="muted">—</span>}</td><td>{c.change_pct ?? <span className="muted">—</span>}</td></>}
                </tr>))}</tbody>
            </table>
            {s.post_release_30min && <p className="small">First 30 min after release: high {s.post_release_30min.high} · low {s.post_release_30min.low} ·
              {" "}{s.post_release_30min.bars} bars · volume {s.post_release_30min.volume.toLocaleString("en-US")}</p>}
          </div>
        </div>
        {s.reference && <ReplayCosts key={e.id} reference={s.reference.close} moves={s.recorded_changes ?? []} />}
      </>}
    </div>
  );
}

const costFields = [
  { label: "Position value ($)", initial: "1000", min: "0.01" },
  { label: "Round-trip spread (bp)", initial: "2", min: "0" },
  { label: "Slippage per side (bp)", initial: "1", min: "0" },
  { label: "Round-trip fees ($)", initial: "0", min: "0" },
] as const;
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const dollars = (value: number) => usd.format(Math.abs(value) < 0.005 ? 0 : value);

function ReplayCosts({ reference, moves }: { reference: number; moves: NonNullable<Series["recorded_changes"]> }) {
  const [inputs, setInputs] = useState<string[]>(() => costFields.map((field) => field.initial));
  const [position, spread, slippage, fees] = inputs.map((value) => value === "" ? NaN : Number(value));
  const executionBps = spread + 2 * slippage;
  const breakEvenBps = executionBps + (fees / position) * 10_000;
  const baseCost = position * (executionBps / 10_000) + fees;
  const stressCost = position * (2 * executionBps / 10_000) + fees;
  const valid = position >= 0.01 && spread >= 0 && slippage >= 0 && fees >= 0
    && [position, baseCost, stressCost, breakEvenBps].every(Number.isFinite);
  if (!Number.isFinite(reference) || reference <= 0 || !moves.some((move) => Number.isFinite(move.close))) return null;

  return (
    <details className="mi-costs">
      <summary>What would trading costs do to this move?</summary>
      <p className="small muted">Hypothetical long position from the replay reference close. Default inputs are examples. The stressed scenario doubles spread and slippage and keeps fees fixed. One basis point (bp) is 0.01%.</p>
      <div className="mi-cost-inputs">
        {costFields.map((field, index) => (
          <label className="small" key={field.label}>{field.label}
            <input type="number" inputMode="decimal" min={field.min} step="any" value={inputs[index]}
              onChange={(event) => setInputs(inputs.map((value, i) => i === index ? event.target.value : value))} />
          </label>
        ))}
      </div>
      {!valid ? <p className="small warn" role="status">Enter a position value of at least $0.01 and nonnegative costs.</p> : <>
        <p className="small" aria-live="polite">Break-even move: <strong>{breakEvenBps.toFixed(2)} bp</strong> · Estimated cost: {dollars(baseCost)} base / {dollars(stressCost)} stressed</p>
        <div className="scroll"><table className="q-table" aria-label="Hypothetical results after trading costs">
          <thead><tr><th>After release</th><th>Gross move</th><th>Gross P&amp;L</th><th>Net · base</th><th>Net · stressed</th></tr></thead>
          <tbody>{moves.map(({ after_min, close }) => {
            const move = close === null ? NaN : (close - reference) / reference;
            const gross = position * move;
            const baseNet = gross - baseCost;
            const stressNet = gross - stressCost;
            return <tr key={after_min}><td>+{after_min} min</td>{[move * 10_000, gross, baseNet, stressNet].every(Number.isFinite) ? <>
              <td>{(move * 10_000).toFixed(2)} bp</td><td>{dollars(gross)}</td>
              <td className={baseNet <= -0.005 ? "warn" : undefined}>{dollars(baseNet)}</td>
              <td className={stressNet <= -0.005 ? "warn" : undefined}>{dollars(stressNet)}</td>
            </> : <td className="muted" colSpan={4}>{close === null ? "Stored close unavailable" : "Result unavailable for these inputs"}</td>}</tr>;
          })}</tbody>
        </table></div>
      </>}
      <p className="small muted">Costs are modeled on starting position value. The replay has no observed fills or market impact.</p>
    </details>
  );
}

const W = 640, H = 240, PAD = { l: 64, r: 14, t: 18, b: 30 };

function MiniChart({ s, e }: { s: Series; e: Ev }) {
  const bars = s.bars ?? [];
  const t0 = Date.parse(s.window_start_utc!), t1 = Date.parse(s.window_end_utc!);
  const rel = Date.parse(e.release_utc);
  const x = (t: number) => PAD.l + ((t - t0) / (t1 - t0)) * (W - PAD.l - PAD.r);
  const { lo, hi, path } = useMemo(() => {
    if (!bars.length) return { lo: 0, hi: 1, path: "" };
    const lo = Math.min(...bars.map((b) => b.l)), hi = Math.max(...bars.map((b) => b.h));
    const span = hi - lo || 1;
    const yy = (p: number) => PAD.t + (1 - (p - lo) / span) * (H - PAD.t - PAD.b);
    let d = "", prev = -Infinity;
    for (const b of bars) {
      const t = Date.parse(b.t);
      d += `${t - prev > 60_000 ? "M" : "L"}${x(t + 60_000).toFixed(1)},${yy(b.c).toFixed(1)}`;   // break the line at every missing minute
      prev = t;
    }
    return { lo, hi, path: d };
  }, [bars, t0, t1]);
  const span = hi - lo || 1;
  const y = (p: number) => PAD.t + (1 - (p - lo) / span) * (H - PAD.t - PAD.b);
  const open = s.session ? Date.parse(s.session.open_utc) : null;
  const ticks = [t0, rel, t1];
  return (
    <figure className="chart mi-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${s.symbol} 1-minute closes around ${e.release}, ${bars.length} stored bars, release marker at ${hm(e.release_utc)} ET`}>
        {open !== null && open > t0 && <rect x={PAD.l} y={PAD.t} width={Math.max(0, x(Math.min(open, t1)) - PAD.l)} height={H - PAD.t - PAD.b} className="mi-premarket" />}
        {(s.coverage?.missing_ranges ?? []).map((r) => (
          <rect key={r.from_utc} x={x(Date.parse(r.from_utc))} y={PAD.t} width={Math.max(1, x(Date.parse(r.to_utc)) - x(Date.parse(r.from_utc)))}
                height={H - PAD.t - PAD.b} className="mi-missing"><title>no stored bar {hm(r.from_utc)}–{hm(r.to_utc)} ET</title></rect>))}
        {bars.length > 0 && [lo, (lo + hi) / 2, hi].map((p) => (
          <g key={p}><line x1={PAD.l} x2={W - PAD.r} y1={y(p)} y2={y(p)} className="grid" />
            <text x={PAD.l - 6} y={y(p) + 4} className="axis" textAnchor="end">{p.toFixed(2)}</text></g>))}
        {ticks.map((t, i) => <text key={t} x={x(t)} y={H - 8} className="axis" textAnchor={i === 0 ? "start" : i === 2 ? "end" : "middle"}>{hm(new Date(t).toISOString())}</text>)}
        {path && <path d={path} className="price" />}
        <line x1={x(rel)} x2={x(rel)} y1={PAD.t - 6} y2={H - PAD.b} className="mi-event" />
        <text x={x(rel) + 4} y={PAD.t + 4} className="axis mi-event-label">release {hm(e.release_utc)} ET</text>
        {bars.length === 0 && <text x={W / 2} y={H / 2} className="axis" textAnchor="middle">no stored bar in this window</text>}
      </svg>
      <figcaption>{s.symbol} · 1-minute closes (line drawn at each bar's end; broken where a minute has no stored bar) · shaded = before the
        regular open · red band = no stored bar · feed {s.feed_label}</figcaption>
    </figure>
  );
}
