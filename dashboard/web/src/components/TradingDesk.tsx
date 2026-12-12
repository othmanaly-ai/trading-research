import { useEffect, useMemo, useRef, useState } from "react";
import { useLiveJson } from "../useLiveJson";
import "./TradingDesk.css";
import SignalWell, { spinOf, type Well } from "./SignalWell";

// Trading desk (/api/trading-desk): local UT Bot signals (same engine as Shadow scanner) plus stored LIVE / PAPER /
// REPLAY records. READ-ONLY: nothing here sends, changes or cancels an order.
type J = Record<string, unknown>;
interface Bar { t: string; o: number; h: number; l: number; c: number }
interface Sig { t: string; signal: "BUY" | "SELL"; close: number; stop: number; source: string;
  decision: { source: string; detail: string; at: string } | null }
interface Stats { net: number | null; closed_trades: number | null; win_rate?: number | null; max_drawdown?: number | null;
  max_drawdown_pct?: number | null; fees?: number | null; fees_note?: string | null; note?: string; trades?: J[] }
interface Book { source: string; state: string; as_of?: string; file?: string;
  positions: { symbol: string; side: string; qty: string; fill_price: string | null; protection: string }[];
  orders: { symbol: string; role: string; qty: string; status: string; client_order_id?: string }[] }
interface Act { at: string; kind: "signal" | "decision" | "order" | "error"; source: string; text: string; record: J }
interface Desk { label: string; symbol: string; signal_source: string; periods: string[]; checked_utc: string;
  ut_settings: { key_value: number; atr_period: number; warmup_bars: number };
  freshness: { status: string; error: string | null; last_candle_open: string | null; age_min: number | null;
    last_closed_candle: string | null; last_signal: string | null };
  well: Well | null;
  bars: Bar[]; stop: { t: string; stop: number }[]; signals: Sig[];
  fills: { source: string; role: string; price: string; qty: string; candle: string | null }[];
  performance: Record<"LIVE" | "PAPER" | "REPLAY", { label: string; periods: Record<string, Stats> }>;
  books: Book[]; activity: Act[] }

const SRC = ["LIVE", "PAPER", "REPLAY"] as const;
const Chev = ({ left }: { left?: boolean }) => <svg viewBox="0 0 12 12" aria-hidden="true"><path d={left ? "M7.5 2.5 4 6l3.5 3.5" : "M4.5 2.5 8 6 4.5 9.5"}
  fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>;
const Dot = () => <svg viewBox="0 0 8 8" aria-hidden="true"><circle cx="4" cy="4" r="4" fill="currentColor" /></svg>;
const SRC_CLASS: Record<string, string> = { LIVE: "td-live-src", PAPER: "td-paper", REPLAY: "td-replay" };
const PROOF: Record<string, string> = { REPLAY: "demo replay ledger · synthetic" };
const PERIOD: Record<string, string> = { today: "Today", week: "Week", month: "Month", all: "All" };
const WIN = 96;                                       // candles in view: 8 hours of 5-minute candles
const et = (s?: string | null, sec = false) => (s ? new Date(s).toLocaleString("en-US", { timeZone: "America/New_York",
  hour12: false, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", ...(sec ? { second: "2-digit" } : {}) }) + " ET" : "—");
const px = (p: number | string | null | undefined) => { const n = Number(p); return p == null || Number.isNaN(n) ? "—"
  : n >= 1000 ? n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : n.toPrecision(5); };
const money = (n: number | null | undefined) => (n == null ? null : `${n < 0 ? "−" : n > 0 ? "+" : ""}$${Math.abs(n).toLocaleString("en-US",
  { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
const pct = (n: number | null | undefined) => (n == null ? "—" : `${(n * 100).toFixed(0)}%`);

const Panel = ({ cls, dot, title, sub, badge, foot, children }: { cls: string; dot: string; title: string; sub?: React.ReactNode;
  badge?: React.ReactNode; foot?: string; children: React.ReactNode }) =>
  <section className={`td-panel ${cls}`} aria-label={title}>
    <header className="td-ph"><i className={`td-pdot ${dot}`} /><h3>{title}</h3>{sub && <span className="td-psub">{sub}</span>}
      {badge && <span className="td-pbadge">{badge}</span>}</header>
    <div className="td-pbody">{children}</div>
    {foot && <footer className="td-pf">{foot}</footer>}
  </section>;
const cell = (n: number | null | undefined) => (n == null ? "—" : `${n < 0 ? "−" : n > 0 ? "+" : ""}$${Math.abs(n) >= 100 ? Math.round(Math.abs(n)).toLocaleString("en-US") : Math.abs(n).toFixed(2)}`);

function Wallet({ data, period, setPeriod, src, setSrc }: { data: Desk; period: string; setPeriod: (p: string) => void;
  src: typeof SRC[number]; setSrc: (s: typeof SRC[number]) => void }) {
  const s = data.performance[src].periods[period], m = money(s.net);
  const proof = (s.trades?.[0] as { file?: string } | undefined)?.file ?? PROOF[src];
  const nets = SRC.flatMap((k) => data.periods.map((p) => Math.abs(data.performance[k].periods[p].net ?? 0))), top = Math.max(1, ...nets);
  return (<div className={`td-wallet ${SRC_CLASS[src]}`}>
    <div className="td-wallet-head">
      <div className="td-seg" role="tablist" aria-label="Source">{SRC.map((k) => <button key={k} type="button" role="tab" aria-selected={k === src}
        className={k === src ? "on" : ""} onClick={() => setSrc(k)}>{k}</button>)}</div>
      <div className="td-pills" role="tablist" aria-label="Period">{data.periods.map((p) =>
        <button key={p} type="button" role="tab" aria-selected={p === period} className={p === period ? "on" : ""}
          onClick={() => setPeriod(p)}>{PERIOD[p]}</button>)}</div>
    </div>
    <div className={`td-big${s.net == null ? " empty" : s.net < 0 ? " neg" : s.net > 0 ? " pos" : ""}`}>{m ?? "No records"}</div>
    <div className="td-sub"><span className="td-tag">{src}</span> {data.performance[src].label.split(" · ").slice(1).join(" · ")}
      {" · "}{s.note ? s.note : s.closed_trades ? `${s.closed_trades} closed trade${s.closed_trades === 1 ? "" : "s"}` : "no closed trades recorded"}</div>
    <dl className="td-kv">
      <div><dt>Fees</dt><dd title={s.fees_note ?? ""}>{s.fees != null ? money(-s.fees) : s.fees_note?.startsWith("modeled") ? "in net" : s.fees_note ? "not recorded" : "—"}</dd></div>
      <div><dt>Closed</dt><dd>{s.closed_trades ?? "—"}</dd></div>
      <div><dt>Win rate</dt><dd>{pct(s.win_rate)}</dd></div>
      <div><dt>Drawdown</dt><dd>{s.max_drawdown != null ? money(-s.max_drawdown) : s.max_drawdown_pct != null ? `${(s.max_drawdown_pct * 100).toFixed(2)}%` : "—"}</dd></div>
    </dl>
    <table className="td-matrix" aria-label="Net P&L by source and period">
      <caption>Net matrix · source × period</caption>
      <thead><tr><th />{data.periods.map((p) => <th key={p}>{PERIOD[p]}</th>)}</tr></thead>
      <tbody>{SRC.map((k) => <tr key={k}><th>{k}</th>{data.periods.map((p) => { const n = data.performance[k].periods[p].net, on = k === src && p === period;
        const a = n == null || n === 0 ? 0 : 0.12 + 0.5 * Math.abs(n) / top;
        return <td key={p}><button type="button" className={`${n == null ? "nil" : n < 0 ? "neg" : n > 0 ? "pos" : ""}${on ? " on" : ""}`}
          style={{ ["--a" as string]: a }} aria-pressed={on} onClick={() => { setSrc(k); setPeriod(p); }}>{cell(n)}</button></td>; })}</tr>)}</tbody>
    </table>
    <p className="td-proof" title={proof ?? ""}>{proof ? `record: ${proof}` : "record: none yet"}</p>
  </div>);
}

function Spark({ v, cls }: { v: number[]; cls: string }) {
  if (v.length < 2) return <svg className="td-spark" viewBox="0 0 64 20" aria-hidden="true" />;
  const lo = Math.min(...v), hi = Math.max(...v), sp = hi - lo || 1;
  return <svg className={`td-spark ${cls}`} viewBox="0 0 64 20" aria-hidden="true"><path
    d={v.map((c, i) => `${i ? "L" : "M"}${(i / (v.length - 1) * 62 + 1).toFixed(1)},${(18 - (c - lo) / sp * 16).toFixed(1)}`).join("")} /></svg>;
}

function Chart({ data, sel, onPick, end, setEnd, fresh }: { data: Desk; sel: string | null; onPick: (t: string) => void;
  end: number | null; setEnd: (n: number | null) => void; fresh: string | null }) {
  const [narrow, setNarrow] = useState(() => matchMedia("(max-width: 900px)").matches);
  useEffect(() => { const m = matchMedia("(max-width: 900px)"), on = () => setNarrow(m.matches);
    m.addEventListener("change", on); return () => m.removeEventListener("change", on); }, []);
  const all = data.bars, n = all.length;
  const stop = end ?? n, start = Math.max(0, stop - WIN), bars = all.slice(start, stop);
  if (!bars.length) return <div className="td-empty">No candles: {data.freshness.error ?? "the candle feed returned nothing"}.</div>;
  const W = narrow ? 420 : 900, H = narrow ? 300 : 340, P = { l: 8, r: 70, t: 22, b: 24 };   // phones get a narrower canvas so 11 px labels stay 11 px
  const stops = new Map(data.stop.map((s) => [s.t, s.stop]));
  const vals = bars.flatMap((b) => [b.h, b.l, ...(stops.has(b.t) ? [stops.get(b.t)!] : [])]);
  const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  const step = (W - P.l - P.r) / bars.length, idx = new Map(bars.map((b, i) => [b.t, i]));
  const x = (i: number) => P.l + (i + 0.5) * step, y = (p: number) => P.t + (1 - (p - lo) / span) * (H - P.t - P.b);
  const sline = bars.filter((b) => stops.has(b.t)).map((b, k) => `${k ? "L" : "M"}${x(idx.get(b.t)!).toFixed(1)},${y(stops.get(b.t)!).toFixed(1)}`).join("");
  const selI = sel != null ? idx.get(sel) : undefined;
  return (<figure className="td-chart-fig">
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${data.symbol} 5-minute candles ${et(bars[0].t)} to ${et(bars[bars.length - 1].t)}, UT Bot trailing stop and signals`}>
      {[lo, lo + span / 2, hi].map((p) => <g key={p}><line x1={P.l} x2={W - P.r} y1={y(p)} y2={y(p)} className="td-grid" />
        <text x={W - P.r + 6} y={y(p) + 4} className="td-axis">{px(p)}</text></g>)}
      {selI !== undefined && <rect x={x(selI) - step / 2 - 1} width={step + 2} y={P.t} height={H - P.t - P.b} className="td-band-sel" />}
      {bars.map((b, i) => { const up = b.c >= b.o; return <g key={b.t} className={up ? "td-up" : "td-dn"}>
        <line x1={x(i)} x2={x(i)} y1={y(b.h)} y2={y(b.l)} />
        <rect x={x(i) - step * 0.33} width={Math.max(step * 0.66, 1)} y={y(Math.max(b.o, b.c))} height={Math.max(Math.abs(y(b.o) - y(b.c)), 1)} /></g>; })}
      {sline && <path d={sline} className="td-stop" />}
      {data.fills.filter((f) => f.candle && idx.has(f.candle)).map((f, k) => { const i = idx.get(f.candle!)!;
        return <g key={k} className="td-fill"><title>{`${f.source} ${f.role} fill ${f.qty} @ ${f.price}`}</title>
          <rect x={x(i) - 5} y={y(Number(f.price)) - 5} width={10} height={10} transform={`rotate(45 ${x(i)} ${y(Number(f.price))})`} /></g>; })}
      {data.signals.filter((s) => idx.has(s.t)).map((s) => { const i = idx.get(s.t)!, b = bars[i], buy = s.signal === "BUY", on = s.t === sel;
        const d = buy ? 1 : -1, y0 = buy ? y(b.l) + 3 : y(b.h) - 3, y1 = y0 + d * 16, named = on || s.t === data.signals[0]?.t;
        const late = x(i) > P.l + (W - P.l - P.r) * 0.8, lx = late ? x(i) - 6 : x(i) + 6;   // near the axis: label reads leftward
        return <g key={s.t} className={`td-mk ${buy ? "buy" : "sell"}${on ? " on" : ""}${s.t === fresh ? " td-new" : ""}`}
          onClick={() => onPick(s.t)} role="button" tabIndex={-1}>
          <title>{`UT ${s.signal} · ${et(s.t)} · close ${px(s.close)} · stop ${px(s.stop)}`}</title>
          <rect x={x(i) - 7} y={Math.min(y0, y1) - 6} width={14} height={28} className="td-hit" />
          <line x1={x(i)} x2={x(i)} y1={y0} y2={y1} className="td-tick" />
          <circle cx={x(i)} cy={y1 + d * 3.5} r={on ? 5 : 3.5} className="td-dot" />
          {named && <text x={lx} y={y1 + d * (buy ? 14 : 8)} className="td-tlabel" textAnchor={late ? "end" : "start"}>{s.signal} {et(s.t).replace(/^.*, /, "").replace(" ET", "")}</text>}
          {on && <circle cx={x(i)} cy={y1 + d * 3.5} r={10} className="td-ring" />}</g>; })}
      <text x={P.l} y={H - 6} className="td-axis">{et(bars[0].t)}</text>
      <text x={W - P.r} y={H - 6} className="td-axis" textAnchor="end">{et(bars[bars.length - 1].t)}</text>
    </svg>
    <figcaption className="td-cap">
      <button type="button" disabled={start === 0} onClick={() => setEnd(Math.max(WIN, start))}><Chev left />Earlier</button>
      <button type="button" disabled={end === null} onClick={() => setEnd(end === null || end + WIN >= n ? null : end + WIN)}>Later<Chev /></button>
      <button type="button" disabled={end === null} onClick={() => setEnd(null)}>Latest</button>
      <span className="td-legend">
        <span><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M6 1v6" stroke="#e8ecf4" /><circle cx="6" cy="9" r="2.4" fill="var(--bg)" stroke="var(--buy)" strokeWidth="1.4" /></svg>BUY transit (below)</span>
        <span><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M6 11V5" stroke="#e8ecf4" /><circle cx="6" cy="3" r="2.4" fill="var(--bg)" stroke="var(--sell)" strokeWidth="1.4" /></svg>SELL transit (above)</span>
        <span><svg viewBox="0 0 12 12" aria-hidden="true"><path d="M0 6h12" stroke="#e8ecf4" strokeOpacity=".7" strokeDasharray="1.5 2.5" /></svg>trailing stop</span>
        <span><svg viewBox="0 0 12 12" aria-hidden="true"><rect x="3" y="3" width="6" height="6" transform="rotate(45 6 6)" fill="var(--fill)" /></svg>
          fills{data.fills.length ? "" : " (none here)"}</span>
        <span>completed candles only</span></span>
    </figcaption>
  </figure>);
}

function Books({ books }: { books: Book[] }) {
  return (<div className="td-books">
    {books.map((b) => <div key={b.source} className="td-book">
      <div className="td-book-head"><span className="td-tag">{b.source}</span>
        <span className={`td-state s-${b.state.replace(/\s/g, "-").toLowerCase()}`}>{b.state}</span>
        <span className="td-muted">{b.as_of ? `broker confirmed ${et(b.as_of, true)}` : "no runner record"}</span></div>
      {b.positions.length > 0 && <table className="td-table"><thead><tr><th>Symbol</th><th>Side</th><th>Qty</th><th>Fill price</th><th>Protection</th></tr></thead>
        <tbody>{b.positions.map((p, i) => <tr key={i}><td>{p.symbol}</td><td>{p.side}</td><td className="num">{p.qty}</td>
          <td className="num">{px(p.fill_price)}</td><td>{p.protection}</td></tr>)}</tbody></table>}
      {b.orders.length > 0 && <table className="td-table"><thead><tr><th>Working order</th><th>Role</th><th>Qty</th><th>Status</th></tr></thead>
        <tbody>{b.orders.map((o, i) => <tr key={i}><td>{o.symbol}</td><td>{o.role}</td><td className="num">{o.qty}</td><td>{o.status}</td></tr>)}</tbody></table>}
      {b.state === "FLAT" && <p className="td-muted">Flat: no position and no working order at the last broker confirmation.</p>}
      {b.state === "NO RECORD" && <p className="td-muted">No {b.source.toLowerCase()} session recorded, so there is nothing to show.</p>}
    </div>)}
  </div>);
}

export default function TradingDesk() {
  const [tick, setTick] = useState(0);
  const [period, setPeriod] = useState("all");
  const [srcPick, setSrc] = useState<typeof SRC[number] | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [end, setEnd] = useState<number | null>(null);
  const [rec, setRec] = useState<Act | null>(null);
  const [fresh, setFresh] = useState<string | null>(null);
  const seen = useRef<string | null | undefined>(undefined);
  useEffect(() => { const h = setInterval(() => setTick((k) => k + 1), 15000); return () => clearInterval(h); }, []);
  const { data, error } = useLiveJson<Desk>("/api/trading-desk", tick);
  const newest = data?.signals[0]?.t ?? null;
  useEffect(() => {                                   // motion only for a signal first observed while the page is open
    if (data === null) return;
    if (seen.current !== undefined && newest && newest !== seen.current) setFresh(newest);
    seen.current = newest;
  }, [data, newest]);
  const index = useMemo(() => new Map((data?.bars ?? []).map((b, i) => [b.t, i])), [data]);

  const pick = (t: string) => {                       // jump the chart window to the signal's candle and highlight it
    setSel(t);
    const i = index.get(t), n = data?.bars.length ?? 0;
    if (i === undefined) return;
    const stop = end ?? n;
    const centred = Math.max(WIN, Math.min(n, i + WIN / 2));
    if (i < stop - WIN || i >= stop) setEnd(centred >= n ? null : centred);
  };

  if (error) return <section className="td"><p className="td-empty">Trading desk unavailable: {error}</p></section>;
  if (!data) return <section className="td"><p className="td-empty">Loading the trading desk…</p></section>;
  const f = data.freshness, w = data.well;
  const src = srcPick ?? (SRC.find((k) => (data.performance[k].periods.all.closed_trades ?? 0) > 0 && k !== "REPLAY") ?? "REPLAY");
  return (<section className="td" aria-label="Trading desk">
    <header className="td-top">
      <div className="td-brand"><strong>Trading desk</strong>
        <span className="td-chip">{data.symbol} · 5m</span><span className="td-chip">{data.signal_source}</span></div>
      <div className="td-status">
        <span className={`td-fresh ${f.status === "FRESH" ? "ok" : "bad"}`}><Dot />{f.status === "FRESH" ? "Candles fresh" : "Candles stale"}</span>
        <span>last candle <b className="num">{et(f.last_candle_open)}</b>{f.age_min != null && <> · {f.age_min} min ago</>}</span>
        <span>last signal <b className="num">{et(f.last_signal)}</b></span>
        <span className="td-off">Order submission disabled</span>
      </div>
    </header>
    {f.status !== "FRESH" && <p className="td-band stale" role="alert">The candle feed is stale{f.error ? ` (${f.error})` : ""}: new signals cannot appear until fresh candles arrive.</p>}

    <div className="td-row r1">
      <Panel cls="p-wallet" dot="d-green" title="Wallet" sub="realized net · sources kept apart" foot="runner ledgers · replay ledger · read-only">
        <Wallet data={data} period={period} setPeriod={setPeriod} src={src} setSrc={setSrc} /></Panel>
      <Panel cls="p-price" dot="d-violet" title="Price" sub={`${data.symbol} 5m · UT trailing stop`} badge={<span className="td-bdg">COMPLETED CANDLES</span>}
        foot={`${data.bars.length} candles · ${data.signal_source}`}>
        <div className="td-price"><Chart data={data} sel={sel} onPick={pick} end={end} setEnd={setEnd} fresh={fresh} />
          {w && <dl className="td-side">
            <div><dt>close</dt><dd className="c-white">{px(w.close)}</dd></div>
            <div><dt>stop</dt><dd className="c-violet">{px(w.stop)}</dd></div>
            <div><dt>atr %</dt><dd className="c-amber">{w.atr_pct.toFixed(2)}</dd></div>
            <div><dt>pressure</dt><dd className="c-pink">{w.pressure.toFixed(2)}</dd></div>
          </dl>}</div></Panel>
    </div>

    <div className="td-row r2">
      <Panel cls="p-well" dot="d-pink" title="Signal well" sub={`${data.symbol} · price spirals toward the stop · the closer, the deeper`}
        badge={<span className={`td-live ${f.status === "FRESH" ? "" : "off"}`}><Dot />{f.status === "FRESH" ? "UPDATING" : "FROZEN"}</span>}
        foot={`spin from ATR · depth from pressure · ${data.ut_settings.warmup_bars}-candle warm-up`}>
        {w ? <div className="td-well-box">
          <SignalWell well={w} stale={f.status !== "FRESH"} burst={fresh} />
          <dl className="td-well-read">
            <div><dt>Depth</dt><dd className={w.pressure >= 0.8 ? "hot" : ""}>{w.pressure.toFixed(2)}</dd></div>
            <div><dt>Spin</dt><dd>{Math.round(spinOf(w))}°/s</dd></div>
            <div><dt>Flips/hr</dt><dd>{w.per_hour.toFixed(1)}</dd></div>
          </dl>
          <ul className="td-well-tags">
            <li>CLOSE · {px(w.close)}</li>
            <li>STOP · {px(w.stop)}</li>
            <li>ATR · {px(w.atr)}</li>
          </ul>
          <div className={`td-well-call ${w.last_signal?.signal === "SELL" ? "sell" : "buy"}${w.pressure >= 0.8 ? " hot" : ""}`}>
            {w.last_signal ? <button type="button" onClick={() => pick(w.last_signal!.t)}>
              <b className="td-call-h">SIGNAL #{data.signals.length}</b>
              <span>LAST <b>{w.last_signal.signal}</b> {px(w.last_signal.close)} vs STOP {px(w.stop)}</span>
              <span className="td-call-v">{w.pressure >= 0.8 ? "NEAR THE STOP – A FLIP CAN COME NEXT CANDLE" : w.pressure >= 0.4 ? "DRIFTING TOWARD THE STOP – WATCH" : "FAR FROM THE STOP – SIDE HOLDS"}</span>
            </button> : <b>No signal yet</b>}
          </div>
        </div> : <p className="td-empty">The well fills once {data.ut_settings.warmup_bars} closed candles have warmed up the UT Bot.</p>}
      </Panel>
      <Panel cls="p-ladder" dot="d-amber" title="Signal ladder" sub="every UT signal · newest first" badge={<span className="td-bdg">KEY {data.ut_settings.key_value} · ATR {data.ut_settings.atr_period}</span>}
        foot="move = price from the signal close to the next signal (or now); not a trade result">
        {data.signals.length === 0 ? <p className="td-empty">No local signals on the completed candles yet.</p> :
          <ol className="td-feed-list">{data.signals.map((s, k) => {
            const i0 = index.get(s.t), i1 = k > 0 ? index.get(data.signals[k - 1].t) : data.bars.length - 1;
            const closes = i0 === undefined || i1 === undefined ? [] : data.bars.slice(i0, i1 + 1).map((b) => b.c);
            const endC = closes.length ? closes[closes.length - 1] : null, mv = endC == null ? null : (endC - s.close) / s.close;
            const good = mv == null ? "" : (s.signal === "BUY" ? mv > 0 : mv < 0) ? "up" : mv === 0 ? "" : "dn";
            return <li key={s.t}>
            <button type="button" className={`td-sig ${s.signal === "BUY" ? "buy" : "sell"}${s.t === sel ? " on" : ""}${s.t === fresh ? " td-new" : ""}`}
              aria-pressed={s.t === sel} onClick={() => pick(s.t)} title={s.decision ? s.decision.detail : "No Take/Skip recorded"}>
              <span className="td-sig-n">{data.signals.length - k}</span>
              <span className="td-sig-main"><b className="td-sig-side">{s.signal}</b> {data.symbol.replace("/", "")}-5M</span>
              <span className="td-sig-time num">{et(s.t).replace(" ET", "")} · {s.decision ? "decision recorded" : "no Take/Skip"}</span>
              <Spark v={closes.slice(0, 40)} cls={good} />
              <span className={`td-sig-mv num ${good}`}>{mv == null ? "—" : `${mv >= 0 ? "+" : "−"}${Math.abs(mv * 100).toFixed(2)}%`}</span>
              <span className="td-sig-px num">{px(s.close)}</span>
            </button></li>; })}</ol>}
      </Panel>
    </div>

    <div className="td-row r3">
      <Panel cls="p-books" dot="d-cyan" title="Positions" sub="last broker confirmation per source" foot="runner session records · read-only"><Books books={data.books} /></Panel>
      <Panel cls="p-log" dot="d-amber" title="Activity log" sub={`tail -f · ${data.activity.length} events`} foot="click a line to open its record">
        <div className="td-prompt">desk@trading-city:~$ tail -f activity.log</div>
        <ol className="td-log-list">{data.activity.map((a, i) => <li key={i}>
          <button type="button" className={`td-ev k-${a.kind}${rec === a ? " on" : ""}`} onClick={() => setRec(rec === a ? null : a)} aria-expanded={rec === a}>
            <span className="num" title={et(a.at, true)}>{new Date(a.at).toLocaleTimeString("en-US", { timeZone: "America/New_York", hour12: false })}</span>
            <span className="td-ev-kind">{a.kind === "decision" ? "DECN" : a.kind === "signal" ? "SGNL" : a.kind === "order" ? "ORDR" : "ERR"}</span>
            <span className="td-ev-src">{a.source}</span>
            <span className="td-ev-text">{a.text}</span></button>
          {rec === a && <pre className="td-rec">{JSON.stringify(a.record, null, 2)}</pre>}</li>)}</ol>
      </Panel>
    </div>
    <p className="td-foot">{data.label} · checked {et(data.checked_utc, true)} · refreshes every 15 s. Signals are display only: they are not
      orders, not recommendations, and not evidence that they make money.</p>
  </section>);
}
