import { useMemo, useState } from "react";
import { useLiveJson } from "../useLiveJson";

// Strategy Test Bench (trading/dashboard/test_bench.py via /api/test-bench). Read-only: every figure is computed in
// Python from stored records and modeled costs; this view only displays it. Nothing here runs a strategy, re-opens
// an experiment or promotes anything. Missing values stay blank and are named.

interface Run {
  id: string; label: string; kind: "trade_level" | "summary_only" | "refused"; mode: string; strategy: string;
  dates: (string | null)[] | null; feed: string | null; trades: number | null; sessions?: number; source: string;
  recorded_cost_model: string | null; refused_reason?: string | null;
}
interface Point { i: number; date: string | null; equity: number }
interface Metrics {
  available: boolean; reason?: string | null; method?: string | null; label?: string; trades?: number | null;
  gross?: number | null; costs?: number | null; spread?: number | null; slippage?: number | null; fees?: number | null;
  net?: number | null; avg_net_per_trade?: number | null; max_drawdown?: number | null; max_drawdown_pct?: number | null;
  net_return?: number | null; curve?: Point[] | null;
  strongest_day?: { date: string; net: number; share_of_winning_day_profit: number | null; net_without_it: number; note: string } | null;
}
interface Leg { gross: number; costs: number; net: number; spread: number | null; slippage: number | null; fees: number | null }
interface Trade {
  date: string; direction: number | null; shares: number | null; entry_ref: number | null; exit_ref: number | null;
  exit_reason: string | null; recorded_net: number | null; missing: string[]; custom: Leg | null;
}
type Model = { name: string; half_spread_bp: number; slippage_bp: number; sell_fee_bp: number; commission_per_order: number };
interface Payload {
  label: string; error: string | null; runs: Run[]; tiers: Record<string, Model>; thin_sample_below: number;
  selected: null | {
    run: Run; custom_model: Model; development_note: string; scenarios: Record<"recorded" | "base" | "stress" | "custom", Metrics>;
    unavailable_metrics: string[]; trades: Trade[]; warnings: string[]; start_equity: number | null;
    reconciliation?: { recorded_model: string; difference: number; ok: boolean; note: string } | null;
    benchmark: null | { name: string; dates: string[]; assumptions: string; net: number | null; net_return: number | null; trades: number | null };
  };
}

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const money = (v: number | null | undefined) => (v === null || v === undefined ? "—" : usd.format(Math.abs(v) < 0.005 ? 0 : v));
const pct = (v: number | null | undefined, dp = 2) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(dp)}%`);
const tone = (v: number | null | undefined) => (v === null || v === undefined ? "" : v > 0.004 ? "pnl-pos" : v < -0.004 ? "pnl-neg" : "pnl-zero");
const FIELDS = [
  { key: "half_spread_bp", label: "Half-spread per side (bp)" },
  { key: "slippage_bp", label: "Slippage per side (bp)" },
  { key: "sell_fee_bp", label: "Sell-side fee (bp)" },
  { key: "commission", label: "Commission per order ($)" },
] as const;
type Inputs = Record<(typeof FIELDS)[number]["key"], string>;
const fromModel = (m: Model): Inputs => ({ half_spread_bp: String(m.half_spread_bp), slippage_bp: String(m.slippage_bp),
  sell_fee_bp: String(m.sell_fee_bp), commission: String(m.commission_per_order) });
const COLS = [["recorded", "Recorded"], ["base", "Base costs"], ["stress", "Stressed costs"], ["custom", "Your assumptions"]] as const;

export default function TestBenchView() {
  const [run, setRun] = useState(() => new URLSearchParams(window.location.search).get("bench") ?? "synthetic");
  const [inputs, setInputs] = useState<Inputs>({ half_spread_bp: "1", slippage_bp: "2", sell_fee_bp: "0.6", commission: "0" });
  const url = `/api/test-bench?run=${encodeURIComponent(run)}&` + new URLSearchParams(inputs).toString();
  const { data, error } = useLiveJson<Payload>(url, 0);
  const [last, setLast] = useState<Payload | null>(null);
  if (data && data !== last) setLast(data);
  const p = data ?? last;                                   // keep the last result on screen while the next one loads

  if (error && !p) return <p className="panel error">Test bench unavailable: {error}. The city server may need the update that adds /api/test-bench.</p>;
  if (!p) return <p className="empty">Loading test bench…</p>;
  const s = p.selected;
  const tradeRuns = p.runs.filter((r) => r.kind !== "summary_only"), summaryRuns = p.runs.filter((r) => r.kind === "summary_only");
  const custom = s?.scenarios.custom;

  return (
    <div className="tb">
      <p className="mi-banner"><strong>STRATEGY TEST BENCH</strong> · {p.label.replace(/^STRATEGY TEST BENCH: /, "")}</p>
      <div className="tb-controls">
        <label className="small">Run
          <select value={run} onChange={(e) => setRun(e.target.value)} aria-label="Select a run">
            <optgroup label="Trade-level records">{tradeRuns.map((r) => (
              <option key={r.id} value={r.id} disabled={r.kind === "refused"}>{r.label}{r.kind === "refused" ? " (refused)" : ""}</option>))}</optgroup>
            <optgroup label="Summary statistics only">{summaryRuns.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}</optgroup>
          </select>
        </label>
      </div>
      {p.error && <p className="warn" role="status">{p.error}</p>}
      {s && <>
        <dl className="kv tb-facts">
          <dt>Strategy</dt><dd>{s.run.strategy}</dd>
          <dt>Mode</dt><dd>{s.run.mode}</dd>
          <dt>Dates</dt><dd>{s.run.dates?.[0] ?? "—"} to {s.run.dates?.[1] ?? "—"}</dd>
          <dt>Data feed</dt><dd>{s.run.feed ?? "not recorded in this result file"}</dd>
          <dt>Sample</dt><dd>{s.run.trades ?? "—"} trades{s.run.sessions ? ` over ${s.run.sessions} sessions` : ""}</dd>
          <dt>Recorded costs</dt><dd>{s.run.recorded_cost_model ?? "not recorded"}</dd>
          <dt>Source</dt><dd><code>{s.run.source}</code></dd>
        </dl>
        <p className="small muted">{s.development_note}</p>
        {s.warnings.map((w) => <p key={w} className="warn small">{w}</p>)}
        {s.unavailable_metrics.length > 0 && <p className="warn small"><strong>Unavailable for this run:</strong> {s.unavailable_metrics.join("; ")}.</p>}

        <details className="mi-costs" open>
          <summary>Your cost assumptions</summary>
          <p className="small muted">Applied per trade to the pre-cost reference prices, by the backtest's own cost formula. Spread and
            slippage are charged on both the entry and the exit; the fee on the sell side only. One basis point (bp) is 0.01%.</p>
          <div className="tb-presets">{Object.entries(p.tiers).map(([k, m]) => (
            <button key={k} onClick={() => setInputs(fromModel(m))} aria-pressed={FIELDS.every((f) => Number(inputs[f.key]) === Number(fromModel(m)[f.key]))}>
              {k} preset</button>))}</div>
          <div className="mi-cost-inputs">{FIELDS.map((f) => (
            <label className="small" key={f.key}>{f.label}
              <input type="number" inputMode="decimal" min="0" step="any" value={inputs[f.key]}
                onChange={(e) => setInputs({ ...inputs, [f.key]: e.target.value })} />
            </label>))}</div>
        </details>

        {custom?.available && <div className="tb-kpis" aria-live="polite" aria-label="Results under your assumptions">
          <Kpi label="Gross P&L" value={money(custom.gross)} cls={tone(custom.gross)} />
          <Kpi label="Modeled costs" value={money(custom.costs)} />
          <Kpi label="Net P&L" value={money(custom.net)} cls={tone(custom.net)} />
          <Kpi label="Avg net per trade" value={money(custom.avg_net_per_trade)} cls={tone(custom.avg_net_per_trade)} />
          <Kpi label="Max drawdown" value={money(custom.max_drawdown)} sub={pct(custom.max_drawdown_pct)} />
          <Kpi label="Best day's share of winning-day profit" value={pct(custom.strongest_day?.share_of_winning_day_profit, 0)}
            sub={custom.strongest_day ? `${custom.strongest_day.date}: ${money(custom.strongest_day.net)} · without it ${money(custom.strongest_day.net_without_it)}` : "no trades"} />
        </div>}
        {custom && !custom.available && <p className="warn small">Your assumptions: unavailable. {custom.reason}</p>}

        <h3>Recorded vs base vs stressed</h3>
        <div className="scroll"><table className="q-table tb-compare" aria-label="Scenario comparison">
          <thead><tr><th>Metric</th>{COLS.map(([k, l]) => <th key={k}>{l}</th>)}</tr></thead>
          <tbody>
            {([["Trades", (m: Metrics) => m.trades ?? "—"], ["Gross P&L", (m: Metrics) => money(m.gross)],
               ["Spread", (m: Metrics) => money(m.spread)], ["Slippage", (m: Metrics) => money(m.slippage)],
               ["Fees and commission", (m: Metrics) => money(m.fees)], ["Total modeled costs", (m: Metrics) => money(m.costs)],
               ["Net P&L", (m: Metrics) => <span className={tone(m.net)}>{money(m.net)}</span>],
               ["Avg net per trade", (m: Metrics) => money(m.avg_net_per_trade)],
               ["Max drawdown", (m: Metrics) => m.max_drawdown !== null && m.max_drawdown !== undefined ? `${money(m.max_drawdown)} (${pct(m.max_drawdown_pct)})` : pct(m.max_drawdown_pct)],
               ["Best day's share of winning-day profit", (m: Metrics) => pct(m.strongest_day?.share_of_winning_day_profit, 0)],
               ["Net without the best day", (m: Metrics) => money(m.strongest_day?.net_without_it)],
               ["How computed", (m: Metrics) => <span className="small muted">{m.method ?? "—"}</span>],
              ] as const).map(([label, f]) => (
              <tr key={label}><th scope="row">{label}</th>{COLS.map(([k]) => {
                const m = s.scenarios[k];
                return <td key={k}>{m.available ? f(m) : <span className="small muted">unavailable{label === "Trades" ? `: ${m.reason}` : ""}</span>}</td>;
              })}</tr>))}
          </tbody>
        </table></div>
        <p className="small muted">"—" = not stored for this run. The best-day measure is the best day's net P&L divided by the profit of all
          winning days, so it still means something when the total is zero or negative.</p>
        {s.reconciliation && <p className={`small ${s.reconciliation.ok ? "muted" : "warn"}`}>Check: {s.reconciliation.note}
          (difference {money(s.reconciliation.difference)}).</p>}

        <h3>Benchmark</h3>
        {s.benchmark ? <p className="small">{s.benchmark.name}, {s.benchmark.dates.join(" to ")}: net {money(s.benchmark.net)}
          ({pct(s.benchmark.net_return)}), {s.benchmark.trades} trades. <span className="muted">{s.benchmark.assumptions}</span></p>
          : <p className="small muted">None shown: no comparable series is stored for this run's window.</p>}

        <EquityChart s={s.scenarios} start={s.start_equity} />
        {s.trades.length > 0 && <>
          <h3>Trades ({s.trades.length}) · costs and net under your assumptions</h3>
          <div className="scroll"><table className="q-table tb-trades" aria-label="Trade table">
            <thead><tr><th>Date</th><th>Side</th><th>Shares</th><th>Entry ref</th><th>Exit ref</th><th>Exit</th>
              <th>Gross</th><th>Costs</th><th>Net</th><th>Recorded net</th></tr></thead>
            <tbody>{s.trades.map((t, i) => (
              <tr key={i}><td>{t.date}</td><td>{t.direction === 1 ? "long" : t.direction === -1 ? "short" : "—"}</td><td>{t.shares ?? "—"}</td>
                <td>{t.entry_ref?.toFixed(2) ?? "—"}</td><td>{t.exit_ref?.toFixed(2) ?? "—"}</td><td>{t.exit_reason ?? "—"}</td>
                <td>{money(t.custom?.gross)}</td><td>{money(t.custom?.costs)}</td>
                <td className={tone(t.custom?.net)}>{money(t.custom?.net)}</td><td>{money(t.recorded_net)}</td></tr>))}</tbody>
          </table></div>
        </>}
      </>}
    </div>
  );
}

function Kpi({ label, value, sub, cls }: { label: string; value: string; sub?: string; cls?: string }) {
  return <div className="tb-kpi"><span className="small muted">{label}</span><strong className={cls}>{value}</strong>{sub && <span className="small muted">{sub}</span>}</div>;
}

const W = 640, H = 220, PAD = { l: 70, r: 14, t: 14, b: 26 };
const LINES = [["base", "Base costs", "tb-base"], ["stress", "Stressed costs", "tb-stress"], ["custom", "Your assumptions", "price"]] as const;

function EquityChart({ s, start }: { s: Record<string, Metrics>; start: number | null }) {
  const series = LINES.map(([k, l, c]) => ({ k, l, c, pts: s[k]?.available ? s[k].curve ?? null : null })).filter((x) => x.pts && x.pts.length > 1);
  const geo = useMemo(() => {
    const all = series.flatMap((x) => x.pts!.map((p) => p.equity));
    if (!all.length) return null;
    const lo = Math.min(...all), hi = Math.max(...all), span = hi - lo || 1, n = series[0].pts!.length - 1;
    const x = (i: number) => PAD.l + (i / Math.max(1, n)) * (W - PAD.l - PAD.r);
    const y = (v: number) => PAD.t + (1 - (v - lo) / span) * (H - PAD.t - PAD.b);
    return { lo, hi, n, x, y, paths: series.map((sr) => ({ ...sr, d: sr.pts!.map((p, i) => `${i ? "L" : "M"}${x(p.i).toFixed(1)},${y(p.equity).toFixed(1)}`).join("") })) };
  }, [s]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!geo) return <p className="small muted">Equity curve unavailable: no trade-level results for this run.</p>;
  return (
    <figure className="chart tb-chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Equity after each trade, ${geo.n} trades, from ${money(start)}`}>
        {[geo.lo, (geo.lo + geo.hi) / 2, geo.hi].map((v) => <g key={v}><line x1={PAD.l} x2={W - PAD.r} y1={geo.y(v)} y2={geo.y(v)} className="grid" />
          <text x={PAD.l - 6} y={geo.y(v) + 4} className="axis" textAnchor="end">{usd.format(v)}</text></g>)}
        {start !== null && start >= geo.lo && start <= geo.hi && <line x1={PAD.l} x2={W - PAD.r} y1={geo.y(start)} y2={geo.y(start)} className="tb-start" />}
        {geo.paths.map((p) => <path key={p.k} d={p.d} className={p.c} />)}
        <text x={PAD.l} y={H - 6} className="axis">start</text><text x={W - PAD.r} y={H - 6} className="axis" textAnchor="end">trade {geo.n}</text>
      </svg>
      <figcaption>Equity after each trade (net of modeled costs) · {geo.paths.map((p) => <span key={p.k} className={`tb-key ${p.c}`}>{p.l}</span>)}
        · dotted line = starting equity</figcaption>
    </figure>
  );
}
