import { useEffect, useState } from "react";
import { useLiveJson } from "../useLiveJson";

// External Signals (/api/external-signals): BullishAlgo TradingView alerts pulled from the separate webhook receiver.
// DISPLAY ONLY: nothing here feeds a strategy, a signal or an order.
interface Alert { id: number; received_utc: string; last_received_utc: string; deliveries: number; raw: string; valid: boolean;
  is_test: boolean; error: string | null; signal: "BUY" | "SELL" | null; symbol: string | null; exchange: string | null;
  timeframe: string | null; bar_time_utc: string | null; alert_time_utc: string | null; price: number | null;
  marker: string | null; marker_reason: string }
interface Bar { t: string; o: number; h: number; l: number; c: number }
interface Ut { t: string; signal: "BUY" | "SELL"; close: number; stop: number }
interface UtBot { label: string; key_value: number; atr_period: number; warmup_bars: number; closed_bars: number;
  signals: Ut[]; stop: { t: string; stop: number }[] }
interface Data { ut_bot: UtBot; label: string; orders: string; status: string; status_detail: string; checked_utc: string; latest: Alert | null;
  alerts: Alert[]; tests: Alert[]; rejected: Alert[]; real_alert_received: boolean;
  chart: { symbol: string; coins: string[]; meme: string[]; timeframe: string; source: string; bars: Bar[]; error: string | null } }

const GOOD = "#14b8a6", BAD = "#f87171", WARN = "#eab308", TEST = "#94a3b8", UT = "#a78bfa";
const t = (s?: string | null) => (s ? new Date(s).toLocaleString("en-US", { timeZone: "America/New_York", hour12: false,
  month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }) + " ET" : "—");
const W = 760, H = 260, P = { l: 64, r: 24, t: 18, b: 26 };

const px = (p: number) => (p >= 1000 ? p.toFixed(0) : p.toPrecision(5));   // meme coins trade far below $1

function Chart({ symbol, bars, alerts, sel, onPick, ut, uSel, onPickU }: { symbol: string; bars: Bar[]; alerts: Alert[]; sel: number | null;
  onPick: (id: number) => void; ut: UtBot; uSel: string | null; onPickU: (t: string) => void }) {
  if (!bars.length) return <p className="small muted">No candles to draw.</p>;
  const lo = Math.min(...bars.map((b) => b.l)), hi = Math.max(...bars.map((b) => b.h)), span = hi - lo || 1;
  const step = (W - P.l - P.r) / bars.length, idx = new Map(bars.map((b, i) => [b.t, i]));
  const x = (i: number) => P.l + (i + 0.5) * step, y = (p: number) => P.t + (1 - (p - lo) / span) * (H - P.t - P.b);
  const marks = alerts.filter((a) => a.marker && idx.has(a.marker));
  const stopPath = ut.stop.filter((p) => idx.has(p.t) && p.stop >= lo && p.stop <= hi)
    .map((p, k) => `${k ? "L" : "M"}${x(idx.get(p.t)!).toFixed(1)},${y(p.stop).toFixed(1)}`).join("");
  return (<svg viewBox={`0 0 ${W} ${H}`} role="img" style={{ width: "100%", maxWidth: W }}
    aria-label={`${symbol} 5-minute candles, last ${bars.length}, with ${marks.length} alert markers`}>
    {[lo, (lo + hi) / 2, hi].map((p) => <g key={p}><line x1={P.l} x2={W - P.r} y1={y(p)} y2={y(p)} className="grid" />
      <text x={P.l - 6} y={y(p) + 4} className="axis" textAnchor="end">{px(p)}</text></g>)}
    <text x={P.l} y={H - 6} className="axis">{t(bars[0].t)}</text>
    <text x={W - P.r} y={H - 6} className="axis" textAnchor="end">{t(bars[bars.length - 1].t)}</text>
    {bars.map((b, i) => { const up = b.c >= b.o; return <g key={b.t} stroke={up ? GOOD : BAD} fill={up ? GOOD : BAD}>
      <line x1={x(i)} x2={x(i)} y1={y(b.h)} y2={y(b.l)} />
      <rect x={x(i) - Math.max(step * 0.35, 0.5)} width={Math.max(step * 0.7, 1)} y={y(Math.max(b.o, b.c))}
        height={Math.max(Math.abs(y(b.o) - y(b.c)), 1)} /></g>; })}
    {stopPath && <path d={stopPath} fill="none" stroke={UT} strokeWidth={1} strokeDasharray="2 3" />}
    {ut.signals.filter((u) => idx.has(u.t)).map((u) => { const i = idx.get(u.t)!, b = bars[i], buy = u.signal === "BUY", on = u.t === uSel;
      const yy = buy ? y(b.l) + 14 : y(b.h) - 14, s = on ? 7 : 4.5;
      return <g key={u.t} onClick={() => onPickU(u.t)} style={{ cursor: "pointer" }}>
        <title>{`UT BOT ${u.signal} (computed locally) · candle ${t(u.t)}`}</title>
        {on && <circle cx={x(i)} cy={yy} r={s + 7} fill="none" stroke={WARN} strokeWidth={2} />}
        <path d={`M${x(i)},${yy - s} l${s},${s} l${-s},${s} l${-s},${-s} z`} fill={UT} stroke={buy ? GOOD : BAD} strokeWidth={1.5} /></g>; })}
    {marks.map((a) => { const i = idx.get(a.marker!)!, b = bars[i], buy = a.signal === "BUY", on = a.id === sel;
      const yy = buy ? y(b.l) + 6 : y(b.h) - 6, d = buy ? 1 : -1, s = on ? 9 : 6, c = a.is_test ? TEST : buy ? GOOD : BAD;
      return <g key={a.id} onClick={() => onPick(a.id)} style={{ cursor: "pointer" }}>
        <title>{`${a.is_test ? "TEST " : ""}${a.signal} · candle ${t(a.marker)}`}</title>
        {on && <circle cx={x(i)} cy={yy + d * s} r={s + 7} fill="none" stroke={WARN} strokeWidth={2} />}
        <path d={`M${x(i)},${yy} l${-s},${d * s * 1.6} l${2 * s},0 z`} fill={a.is_test ? "none" : c} stroke={c}
          strokeWidth={1.5} strokeDasharray={a.is_test ? "3 2" : undefined} /></g>; })}
  </svg>);
}

function Rows({ list, sel, onPick, label }: { list: Alert[]; sel: number | null; onPick: (id: number) => void; label: string }) {
  return (<div className="scroll" style={{ maxHeight: 260, overflowY: "auto" }}><table className="q-table" aria-label={label}>
    <thead><tr><th>#</th><th>Signal</th><th>Chart</th><th>TF</th><th>Alert time</th><th>Received</th><th>Price</th><th>Deliveries</th><th>Marker</th></tr></thead>
    <tbody>{list.map((a) => <tr key={a.id} tabIndex={0} aria-selected={a.id === sel} onClick={() => onPick(a.id)}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(a.id); } }}
      style={{ cursor: "pointer", outline: a.id === sel ? `2px solid ${WARN}` : undefined }}>
      <td>{a.id}</td>
      <td><strong style={{ color: !a.valid ? BAD : a.signal === "BUY" ? GOOD : BAD }}>{a.is_test && "TEST "}{a.valid ? a.signal : "INVALID"}</strong></td>
      <td>{a.valid ? `${a.exchange}:${a.symbol}` : <span className="small" style={{ color: BAD }}>{a.error}</span>}</td>
      <td>{a.timeframe ?? "—"}</td><td>{t(a.alert_time_utc)}</td><td>{t(a.received_utc)}</td>
      <td>{a.price ?? "—"}</td><td>{a.deliveries}</td><td className="small">{a.marker ? "on chart" : "—"}</td></tr>)}</tbody>
  </table></div>);
}

export default function ExternalSignalsPanel() {
  const [tick, setTick] = useState(0);
  const [sel, setSel] = useState<number | null>(null);
  const [uSel, setUSel] = useState<string | null>(null);
  useEffect(() => { const h = setInterval(() => setTick((n) => n + 1), 15000); return () => clearInterval(h); }, []);
  const [symbol, setSymbol] = useState("BTC/USD");
  const { data, error } = useLiveJson<Data>(`/api/external-signals?symbol=${encodeURIComponent(symbol)}`, tick);
  if (error) return <div className="panel"><h3>External Signals</h3><p style={{ color: BAD }}>Unavailable: {error}</p></div>;
  if (!data) return <p className="empty panel">Loading external signals…</p>;
  const all = [...data.alerts, ...data.tests, ...data.rejected], picked = all.find((a) => a.id === sel) ?? null;
  const ok = data.status === "CONNECTED";
  return (<div className="panel" style={{ marginTop: 12 }} aria-labelledby="xs-title">
    <h3 id="xs-title">External Signals <span className="small muted">BullishAlgo via TradingView · display only · sends no orders</span></h3>
    <p className="warn small">{data.label}</p>
    <p className="small">Receiver: <strong style={{ color: ok ? GOOD : data.status === "NOT_CONFIGURED" ? WARN : BAD }}>{data.status}</strong>
      {" "}· {data.status_detail} · checked {t(data.checked_utc)} · refreshes every 15 s</p>
    <p className="small">{data.latest
      ? <>Latest real alert: <strong style={{ color: data.latest.signal === "BUY" ? GOOD : BAD }}>{data.latest.signal}</strong>{" "}
        {data.latest.exchange}:{data.latest.symbol} · {data.latest.timeframe} · alert {t(data.latest.alert_time_utc)} · received {t(data.latest.received_utc)}</>
      : <strong style={{ color: WARN }}>Waiting for the first real BullishAlgo alert. Until one arrives from TradingView, the connection is not confirmed live.</strong>}</p>
    <p className="small"><label>Coin on the chart{" "}
      <select value={symbol} onChange={(e) => { setSymbol(e.target.value); setSel(null); setUSel(null); }}>
        <optgroup label="Coins">{data.chart.coins.filter((c) => !data.chart.meme.includes(c) && !/^(USD|PAXG)/.test(c))
          .map((c) => <option key={c} value={c}>{c}</option>)}</optgroup>
        <optgroup label="Meme coins">{data.chart.meme.map((c) => <option key={c} value={c}>{c}</option>)}</optgroup>
        <optgroup label="Stablecoins and gold token">{data.chart.coins.filter((c) => /^(USD|PAXG)/.test(c))
          .map((c) => <option key={c} value={c}>{c}</option>)}</optgroup>
      </select></label>{" "}<span className="muted">{data.chart.coins.length} coins with free 5-minute data · showing {data.chart.symbol}</span></p>
    <Chart symbol={data.chart.symbol} bars={data.chart.bars} alerts={[...data.alerts, ...data.tests]} sel={sel} onPick={(id) => { setSel(id); setUSel(null); }}
      ut={data.ut_bot} uSel={uSel} onPickU={(u) => { setUSel(u); setSel(null); }} />
    <p className="small muted">{data.chart.source}{data.chart.error && <span style={{ color: BAD }}> · {data.chart.error}</span>} ·
      filled triangles = real BullishAlgo BUY (green, below) / SELL (red, above); dashed grey = TEST; violet diamonds and dotted
      line = UT Bot computed locally (green edge BUY, red edge SELL). A marker appears only when it matches a drawn candle.</p>
    <h4>UT Bot, computed locally (free) <span className="small muted">{data.ut_bot.signals.length} arrows on {data.ut_bot.closed_bars} closed candles</span></h4>
    <p className="warn small" style={{ borderColor: UT }}>{data.ut_bot.label}</p>
    {data.ut_bot.signals.length ? <div className="scroll" style={{ maxHeight: 200, overflowY: "auto" }}><table className="q-table" aria-label="UT Bot arrows">
      <thead><tr><th>Arrow</th><th>Candle (5-min, closed)</th><th>Close</th><th>Trailing stop</th></tr></thead>
      <tbody>{data.ut_bot.signals.map((u) => <tr key={u.t} tabIndex={0} aria-selected={u.t === uSel}
        onClick={() => { setUSel(u.t); setSel(null); }}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setUSel(u.t); setSel(null); } }}
        style={{ cursor: "pointer", outline: u.t === uSel ? `2px solid ${WARN}` : undefined }}>
        <td><strong style={{ color: u.signal === "BUY" ? GOOD : BAD }}>UT {u.signal}</strong></td><td>{t(u.t)}</td>
        <td>{px(u.close)}</td><td>{px(u.stop)}</td></tr>)}</tbody></table></div>
      : <p className="small muted">No UT Bot arrows in the drawn candles.</p>}
    {picked && <div className="panel" style={{ borderColor: WARN }}>
      <h4 style={{ marginTop: 0 }}>Alert #{picked.id} {picked.is_test && <span style={{ color: TEST }}>· TEST</span>}</h4>
      <p className="small">{picked.valid ? `${picked.signal} ${picked.exchange}:${picked.symbol} · timeframe ${picked.timeframe} · bar ${t(picked.bar_time_utc)}` : <span style={{ color: BAD }}>INVALID: {picked.error}</span>}
        {" "}· first received {t(picked.received_utc)} · last {t(picked.last_received_utc)} · {picked.deliveries} deliveries
        {" "}· marker: <strong>{picked.marker ? `candle ${t(picked.marker)}` : picked.marker_reason}</strong></p>
      <pre className="small" style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{picked.raw}</pre></div>}
    <h4>Real BullishAlgo history ({data.alerts.length})</h4>
    {data.alerts.length ? <Rows list={data.alerts} sel={sel} onPick={setSel} label="BullishAlgo alerts" /> : <p className="small muted">None yet.</p>}
    <details open={data.rejected.length > 0}><summary className="small">Rejected messages: not identified as a BullishAlgo signal ({data.rejected.length})</summary>
      {data.rejected.length > 0 && <Rows list={data.rejected} sel={sel} onPick={setSel} label="Rejected messages" />}</details>
    <details><summary className="small">TEST alerts, kept out of the real history ({data.tests.length})</summary>
      {data.tests.length > 0 && <Rows list={data.tests} sel={sel} onPick={setSel} label="Test alerts" />}</details>
  </div>);
}
