import { Fragment, useState } from "react";

// Fill Quality Journal (part of /api/paper-readiness). Display only: every number comes from
// trading/dashboard/fill_journal.py. SYNTHETIC and PAPER sessions are separate sources and stay labelled.

interface Quote { symbol: string; t: string; bid: number; ask: number }
interface Row { at_utc: string; seq: number | null; event: string; flag: string | null; elapsed_s: number | null; unprotected?: boolean }
interface Gap { from_utc: string; to_utc: string | null; seconds: number | null; open: boolean; symbol?: string }
interface Quality {
  side: string; filled_qty: string; avg_fill_price: number | null; submitted_utc: string | null; quote: Quote | null;
  quote_age_s: number | null; mid: number | null; diff_per_share: number | null; diff_bp: number | null; diff_total: number | null;
  status: "MEASURED" | "UNMEASURED"; reason: string | null;
}
interface Order {
  order_id: string; symbol: string; side: string; purpose: string; qty: string; expected: string; state: string;
  state_label: string; submit_attempts: number; timeline: Row[]; quality: Quality; unprotected_after_fill: Gap | null; anomalies: string[];
}
interface Metric { value: number | null; n: number; basis: string }
export interface Journal {
  orders: Order[]; events: number; duplicates: number; quotes: number | null; quotes_note: string | null;
  summary: {
    fill_rate_qty: Metric & { filled: string; ordered: string }; orders_filled: Metric; rejected: Metric; cancelled: Metric;
    worst_price_difference: Metric & { per_share: number | null; order_id: string | null; of: number };
    longest_unprotected: Metric & { interval: Gap | null };
  };
}
export interface JournalSource { key: string; kind: "SYNTHETIC" | "PAPER"; title: string; label: string; journal: Journal }

const OK = "#14b8a6", BAD = "#ef4444", WARN = "#eab308", INFO = "#38bdf8", UNK = "#a855f7", DIM = "#64748b";
const hms = (iso: string | null | undefined) => (iso ? iso.slice(11, 19) : "—");
const secs = (s: number | null | undefined) => (s === null || s === undefined ? "—" : s < 120 ? `${s} s` : `${(s / 60).toFixed(1)} min`);
const signed = (x: number, d: number) => `${x > 0 ? "+" : ""}${x.toFixed(d)}`;
const short = (id: string) => id.split(":").slice(-2).join(":");

function Kpi({ title, value, color, sub }: { title: string; value: string; color?: string; sub: string }) {
  return <div className="tb-kpi"><span className="small muted">{title}</span><strong style={{ color }}>{value}</strong><span className="small">{sub}</span></div>;
}

function Diff({ q }: { q: Quality }) {
  if (q.status !== "MEASURED" || q.diff_per_share === null || q.diff_bp === null)
    return <span title={q.reason ?? ""}><strong style={{ color: UNK }}>Unmeasured</strong> <span className="small muted">{q.reason}</span></span>;
  return <span><strong style={{ color: q.diff_per_share > 0 ? BAD : OK }}>{signed(q.diff_bp, 2)} bp</strong>{" "}
    <span className="small">{signed(q.diff_per_share, 4)} $/sh · {signed(q.diff_total ?? 0, 2)} $ vs mid {q.mid}</span></span>;
}

export default function FillJournalView({ sources }: { sources: JournalSource[] }) {
  const [key, setKey] = useState(sources[0]?.key ?? "");
  const [open, setOpen] = useState<string | null>(null);
  const src = sources.find((s) => s.key === key) ?? sources[0];
  if (!src) return null;
  const j = src.journal, s = j.summary, kindCol = src.kind === "PAPER" ? INFO : WARN;
  const w = s.worst_price_difference, lu = s.longest_unprotected;
  return (
    <section aria-label="Fill quality journal">
      <h3 style={{ marginTop: "0.8em" }}>Fill quality journal{" "}
        <select value={src.key} onChange={(e) => { setKey(e.target.value); setOpen(null); }} aria-label="Journal session">
          {sources.map((x) => <option key={x.key} value={x.key}>{x.kind} · {x.title}</option>)}</select></h3>
      <p className="small"><strong style={{ color: kindCol }}>{src.kind}</strong> · {src.label.replace(/^(SYNTHETIC|PAPER) · /, "")} · {j.events} ledger events ·{" "}
        repeated deliveries kept apart: {j.duplicates} · quotes {j.quotes === null ? <strong style={{ color: UNK }}>none recorded</strong> : j.quotes}</p>
      {j.quotes_note && <p className="small"><strong style={{ color: UNK }}>Price differences Unmeasured:</strong> {j.quotes_note}.</p>}

      <div className="tb-kpis">
        <Kpi title="Fill rate (shares)" value={s.fill_rate_qty.value === null ? "—" : `${(s.fill_rate_qty.value * 100).toFixed(0)}%`}
          sub={`${s.fill_rate_qty.filled} of ${s.fill_rate_qty.ordered} shares · n = ${s.fill_rate_qty.n} entry/exit orders`} />
        <Kpi title="Completely filled" value={`${s.orders_filled.value ?? 0} of ${s.orders_filled.n}`} sub={`n = ${s.orders_filled.n} entry/exit orders`} />
        <Kpi title="Rejected" value={String(s.rejected.value ?? 0)} color={s.rejected.value ? BAD : undefined} sub={`n = ${s.rejected.n} submitted orders`} />
        <Kpi title="Cancelled" value={String(s.cancelled.value ?? 0)} color={s.cancelled.value ? WARN : undefined} sub={`n = ${s.cancelled.n} submitted orders`} />
        <Kpi title="Worst price difference" value={w.value === null ? "Unmeasured" : `${signed(w.value, 2)} bp`}
          color={w.value === null ? UNK : w.value > 0 ? BAD : OK}
          sub={`${w.value === null ? "" : `${signed(w.per_share ?? 0, 4)} $/sh · ${short(w.order_id ?? "")} · `}n = ${w.n} measured of ${w.of} filled`} />
        <Kpi title="Longest without confirmed protection" value={secs(lu.value)} color={lu.value ? BAD : undefined}
          sub={`${lu.interval ? `${lu.interval.symbol} ${hms(lu.interval.from_utc)}→${hms(lu.interval.to_utc)}${lu.interval.open ? " (still open)" : ""} · ` : ""}n = ${lu.n} intervals`} />
      </div>
      <p className="small muted">Price difference: average fill against the last valid quote midpoint recorded at or before the first
        submission. Buys: fill − mid; sells: mid − fill. Positive is a cost. Times are UTC from the ledger (whole seconds).</p>

      <div className="scroll"><table className="q-table" aria-label={`${src.kind} fill quality`} style={{ minWidth: 760 }}>
        <thead><tr><th>Order ({src.kind})</th><th>Expected</th><th>Outcome</th><th>Filled</th><th>Avg fill</th>
          <th>Quote age at submit</th><th>Price difference</th><th>Fill → protection</th></tr></thead>
        <tbody>{j.orders.map((o) => {
          const g = o.unprotected_after_fill, q = o.quality;
          return (<Fragment key={o.order_id}>
            <tr className={open === o.order_id ? "sel" : ""}>
              <td><button type="button" className="cite" aria-expanded={open === o.order_id}
                onClick={() => setOpen(open === o.order_id ? null : o.order_id)}>{short(o.order_id)} · {o.side} {o.symbol}</button></td>
              <td className="small">{o.expected}</td>
              <td><strong style={{ color: o.state === "FILLED" ? OK : o.state === "REJECTED" ? BAD : o.state === "CANCELLED" ? WARN : DIM }}>{o.state_label}</strong></td>
              <td>{q.filled_qty} / {o.qty}</td>
              <td>{q.avg_fill_price ?? "—"}</td>
              <td>{q.quote_age_s === null ? "—" : `${q.quote_age_s} s`}</td>
              <td><Diff q={q} /></td>
              <td>{g ? <strong style={{ color: g.seconds ? BAD : OK }}>{secs(g.seconds)}{g.open ? " · no stop acknowledged" : ""}</strong>
                : <span className="muted">—</span>}</td>
            </tr>
            {open === o.order_id && (<tr><td colSpan={8}>
              <ol className="notes" aria-label={`Timeline of ${o.order_id}`}>{o.timeline.map((r, i) => (
                <li key={i} className="small" style={r.unprotected ? { borderLeft: `3px solid ${BAD}`, paddingLeft: 6 } : undefined}>
                  <code>{hms(r.at_utc)}</code>{r.elapsed_s !== null && <span className="muted"> (+{r.elapsed_s} s)</span>} ·{" "}
                  <strong style={{ color: r.flag === "duplicate" ? UNK : r.flag === "protection" ? OK : r.flag === "quote" ? INFO : undefined }}>{r.event}</strong>
                  {r.seq !== null && <span className="muted"> · event {r.seq}</span>}
                  {r.unprotected && <span style={{ color: BAD }}> · filled, protection not yet confirmed</span>}
                </li>))}
                {g && <li className="small"><strong style={{ color: g.seconds ? BAD : OK }}>First fill → protective stop acknowledged: {secs(g.seconds)}</strong>
                  {g.open && " · no acknowledgement recorded; measured to the last ledger event"}</li>}
                {o.anomalies.map((a) => <li key={a} className="small warn">{a}</li>)}
              </ol></td></tr>)}
          </Fragment>);
        })}</tbody>
      </table></div>
    </section>
  );
}
