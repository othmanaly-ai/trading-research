import { Fragment, lazy, Suspense, useState } from "react";
import { useLiveJson } from "../useLiveJson";
import type { Journal, JournalSource } from "./FillJournalView";

const FillJournalView = lazy(() => import("./FillJournalView"));

// Paper test readiness and order path (/api/paper-readiness). Records only: every status names its evidence, and a
// missing record is UNKNOWN or NOT REACHED, never assumed. SIMULATION and PAPER order paths are separate sources.

type StageKey = "intent" | "checks" | "submission" | "acknowledgement" | "fills" | "protection" | "reconciliation";
interface Stage { status: string; at_utc: string | null; events: number[]; detail: string }
interface PathRow {
  order_id: string; purpose: string; symbol: string; side: string; qty: number; state: string; state_label: string;
  uncertain: boolean; remaining_qty: number; filled_qty: number; avg_fill_price: number | null; reasons: string[];
  stages: Record<StageKey, Stage>; first_utc: string | null; last_utc: string | null;
}
interface Paths {
  stages: StageKey[]; orders: PathRow[]; events: number;
  exposure: { positions: Record<string, number | string>; open_orders: string[]; uncertain_orders: string[];
    unprotected: { symbol: string; unprotected_qty: number; unprotected_since: string | null }[]; flat: boolean };
  last_reconciliation: { kind: string; at_utc: string; seq: number } | null;
}
interface SettingRow { field: string; value: unknown; status: string; meaning: string; decision?: string; source?: string }
interface Blocker { id: string; blocker: string; evidence: string; action: string }
interface RelStages { implemented: string; tested_offline: string; tested_against_paper: string; authorized: string | null }
interface Data {
  label: string; generated_utc: string; note: string; order_submission: string;
  acceptance: { status: string; streak?: number; required?: number; evidence: string; authoritative: string;
    recent?: { session_date: string; classification: string; reasons: string[] }[] };
  account: { status: string; evidence: string } | null;
  authorization: { status: string; evidence: string } | null;
  settings: { all_set: boolean; source: string; not_settings: string;
    groups: { group: string; code: string; label: string; unset: string[]; rows: SettingRow[] }[] };
  stages: { id: string; requirement: string; status: string; label: string; stages: RelStages | null; decision: string | null }[];
  next_blocker: Blocker | null; blockers: Blocker[];
  simulation: Paths & { label: string; scenario: string; title: string; passed: boolean; scenarios: { id: string; title: string }[] };
  paper: { label: string; status: string; note: string; dir?: string;
    sessions: (Partial<Paths> & { session: string; file: string; error?: string; fill_journal?: Journal })[] };
  fill_journal_synthetic: Journal & { label: string; session: string };
}

const OK = "#14b8a6", BAD = "#ef4444", WARN = "#eab308", INFO = "#38bdf8", UNK = "#a855f7", DIM = "#64748b";
const STATUS_COL: Record<string, string> = {
  MET: OK, "NOT MET": BAD, "NOT GIVEN": BAD, UNKNOWN: UNK, DONE: OK, BLOCKED: BAD, UNCERTAIN: WARN, UNPROTECTED: BAD,
  "NOT REACHED": DIM, "NOT APPLICABLE": DIM, NONE: DIM, RECORDED: INFO, TESTED_OFFLINE: INFO, VERIFIED: OK,
  OWNER_DECISION: WARN, MISSING: BAD,
};
const col = (s: string | undefined) => (s && STATUS_COL[s]) ?? WARN;
const yn = (s: string | null | undefined) => (s ?? "UNKNOWN").split(":")[0];
const t = (iso: string | null | undefined) => (iso ? iso.replace("T", " ").replace(/\+00:00$|Z$/, " UTC") : "—");
const short = (id: string) => id.split(":").slice(-1)[0];
// Decimal quantities arrive with an exact text sibling `<symbol>_exact`; show that text once per symbol.
const positionText = (pos: Record<string, number | string>) => {
  const syms = Object.keys(pos).filter((k) => !k.endsWith("_exact"));
  return syms.length ? syms.map((s) => `${s} ${pos[`${s}_exact`] ?? pos[s]}`).join(", ") : "none";
};

function PathTable({ p, source }: { p: Paths; source: "SIMULATION" | "PAPER" }) {
  const [open, setOpen] = useState<string | null>(null);
  return (<>
    <div className="scroll"><table className="q-table" aria-label={`${source} order paths`}>
      <thead><tr><th>Order ({source})</th>{p.stages.map((s) => <th key={s}>{s}</th>)}<th>State</th></tr></thead>
      <tbody>{p.orders.map((o) => (<Fragment key={o.order_id}>
        <tr className={open === o.order_id ? "sel" : ""}>
          <td><button type="button" className="cite" onClick={() => setOpen(open === o.order_id ? null : o.order_id)}
            aria-expanded={open === o.order_id}>{short(o.order_id)} · {o.purpose} {o.side} {o.qty} {o.symbol}</button></td>
          {p.stages.map((s) => <td key={s} title={o.stages[s].detail}>
            <strong style={{ color: col(o.stages[s].status) }}>{o.stages[s].status}</strong></td>)}
          <td><strong style={{ color: o.uncertain ? WARN : DIM }}>{o.state_label}</strong></td>
        </tr>
        {open === o.order_id && (<tr><td colSpan={p.stages.length + 2}>
          <ul className="notes">{p.stages.map((s) => <li key={s} className="small"><strong>{s}</strong> ·{" "}
            <span style={{ color: col(o.stages[s].status) }}>{o.stages[s].status}</span> · {t(o.stages[s].at_utc)} ·{" "}
            {o.stages[s].detail || "—"}{o.stages[s].events.length > 0 && <> · events {o.stages[s].events.join(", ")}</>}</li>)}
            {o.reasons.length > 0 && <li className="small"><strong>Blocked reasons</strong> · {o.reasons.join("; ")}</li>}
          </ul></td></tr>)}
      </Fragment>))}</tbody>
    </table></div>
    <p className="small">Exposure from the ledger: positions{" "}
      {positionText(p.exposure.positions)} ·
      open orders {p.exposure.open_orders.length ? p.exposure.open_orders.map(short).join(", ") : "none"} ·
      uncertain <strong style={{ color: p.exposure.uncertain_orders.length ? WARN : DIM }}>
        {p.exposure.uncertain_orders.length ? p.exposure.uncertain_orders.map(short).join(", ") : "none"}</strong> ·
      unprotected <strong style={{ color: p.exposure.unprotected.length ? BAD : DIM }}>
        {p.exposure.unprotected.length ? p.exposure.unprotected.map((u) => `${u.symbol} ${u.unprotected_qty} since ${t(u.unprotected_since)}`).join(", ") : "none"}</strong> ·
      last reconciliation {p.last_reconciliation ? `${p.last_reconciliation.kind} at ${t(p.last_reconciliation.at_utc)} (event ${p.last_reconciliation.seq})` : "none recorded"} ·{" "}
      <strong style={{ color: p.exposure.flat ? OK : WARN }}>{p.exposure.flat ? "FLAT" : "NOT FLAT"}</strong></p>
  </>);
}

export default function PaperReadinessPanel() {
  const [sid, setSid] = useState<string>("s14");
  const { data, error } = useLiveJson<Data>(`/api/paper-readiness?scenario=${sid}`, 0);
  if (error) return <p className="warn small">Paper test readiness unavailable: {error}</p>;
  if (!data) return <p className="empty">Loading paper test readiness…</p>;
  const a = data.acceptance;
  const journals: JournalSource[] = [
    ...data.paper.sessions.filter((x) => x.fill_journal).reverse().map((x) => ({ key: `paper:${x.session}`, kind: "PAPER" as const,
      title: `session ${x.session}`, label: data.paper.label, journal: x.fill_journal as Journal })),
    { key: "synthetic", kind: "SYNTHETIC", title: data.fill_journal_synthetic.session, label: data.fill_journal_synthetic.label,
      journal: data.fill_journal_synthetic },
  ];
  return (
    <div className="desk-cc" aria-label="Paper test readiness and order path">
      <h3>Paper test readiness and order path <span className="small muted">{data.label} · read {t(data.generated_utc)}</span></h3>

      {data.next_blocker && (<p className="small"><strong style={{ color: BAD }}>Next blocker ({data.next_blocker.id}):</strong>{" "}
        {data.next_blocker.blocker}. <span className="muted">Evidence: {data.next_blocker.evidence || "—"}.</span> Next step: {data.next_blocker.action}.</p>)}

      <div className="scroll"><table className="q-table" aria-label="Readiness summary">
        <thead><tr><th>Prerequisite</th><th>Status</th><th>Evidence</th></tr></thead>
        <tbody>
          <tr><td>Milestone 1 acceptance (five consecutive PASS sessions)</td>
            <td><strong style={{ color: col(a.status) }}>{a.status}{a.streak !== undefined ? ` · ${a.streak} of ${a.required}` : ""}</strong></td>
            <td className="small">{a.evidence}{a.recent?.length ? ` · ${a.recent.map((s) => `${s.session_date} ${s.classification}`).join(", ")}` : ""} · authoritative: <code>{a.authoritative}</code></td></tr>
          <tr><td>Intended paper account confirmed</td><td><strong style={{ color: col(data.account?.status) }}>{data.account?.status ?? "UNKNOWN"}</strong></td>
            <td className="small">{data.account?.evidence ?? "unreadable"}</td></tr>
          <tr><td>Owner settings in code (item 17)</td><td><strong style={{ color: data.settings.all_set ? INFO : BAD }}>{data.settings.all_set ? "RECORDED" : "UNSET"}</strong></td>
            <td className="small">{data.settings.source}. {data.settings.not_settings}.</td></tr>
          <tr><td>Test date and written authorization (S5, S6)</td><td><strong style={{ color: col(data.authorization?.status) }}>{data.authorization?.status ?? "UNKNOWN"}</strong></td>
            <td className="small">{data.authorization?.evidence ?? "unreadable"}</td></tr>
          <tr><td>Order submission</td><td><strong style={{ color: OK }}>DISABLED</strong></td><td className="small">{data.order_submission}</td></tr>
        </tbody>
      </table></div>

      {data.blockers.length > 1 && (<details><summary className="small">All outstanding prerequisites, in order ({data.blockers.length})</summary>
        <ol className="notes">{data.blockers.map((b) => <li key={b.id} className="small"><strong>{b.id}</strong> · {b.blocker}. Evidence: {b.evidence || "—"}. Next: {b.action}.</li>)}</ol></details>)}

      <details><summary className="small">Effective settings ({data.settings.groups.reduce((n, g) => n + g.rows.length, 0)} values; they authorize nothing)</summary>
        {data.settings.groups.map((g) => (<div key={g.group}><p className="small"><strong>{g.group}</strong> · <code>{g.code}</code> · {g.label}</p>
          <div className="scroll"><table className="q-table" aria-label={g.group}>
            <thead><tr><th>Field</th><th>Value</th><th>Source</th><th>Meaning</th></tr></thead>
            <tbody>{g.rows.map((r) => <tr key={r.field}><td><code>{r.field}</code></td>
              <td><strong style={{ color: r.status === "UNSET" ? BAD : INFO }}>{r.status === "UNSET" ? "UNSET" : String(r.value)}</strong></td>
              <td className="small">{r.source ?? r.decision}</td><td className="small">{r.meaning}</td></tr>)}</tbody>
          </table></div></div>))}</details>

      <details><summary className="small">Stages per control: implemented · tested offline · tested against paper · authorized (judged separately)</summary>
        <div className="scroll"><table className="q-table" aria-label="Control stages">
          <thead><tr><th>Item</th><th>Status</th><th>Implemented</th><th>Tested offline</th><th>Tested against paper</th><th>Authorized</th></tr></thead>
          <tbody>{data.stages.map((s) => <tr key={s.id}><td><strong>{s.id}</strong> <span className="small">{s.requirement}</span></td>
            <td><strong style={{ color: col(s.status) }}>{s.label}</strong></td>
            {s.stages ? (["implemented", "tested_offline", "tested_against_paper", "authorized"] as const).map((k) =>
              <td key={k} className="small" title={s.stages?.[k] ?? ""}><strong style={{ color: yn(s.stages?.[k]) === "YES" ? OK : BAD }}>{yn(s.stages?.[k])}</strong></td>)
              : <td colSpan={4} className="small muted">no stages: {s.decision ? `owner decision ${s.decision}` : "not built or not applicable"}</td>}
          </tr>)}</tbody>
        </table></div></details>

      <h3 style={{ marginTop: "0.8em" }}><span style={{ color: INFO }}>PAPER</span> order paths <span className="small muted">{data.paper.label}</span></h3>
      {data.paper.status !== "RECORDED" ? (
        <p className="small"><strong style={{ color: col(data.paper.status) }}>{data.paper.status === "NONE" ? "NO PAPER SESSION" : data.paper.status}</strong> · {data.paper.note}</p>
      ) : data.paper.sessions.map((s) => s.error
        ? <p key={s.session} className="warn small">Session {s.session}: {s.error}</p>
        : <div key={s.session}><p className="small"><strong>Session {s.session}</strong> · {s.events} recorded events · <code>{s.file}</code></p>
            <PathTable p={s as Paths} source="PAPER" /></div>)}

      <Suspense fallback={<p className="empty">Loading fill quality journal…</p>}><FillJournalView sources={journals} /></Suspense>

      <h3 style={{ marginTop: "0.8em" }}><span style={{ color: WARN }}>SIMULATION</span> order paths <span className="small muted">{data.simulation.label}</span></h3>
      <p className="small">Scenario{" "}
        <select value={sid} onChange={(e) => setSid(e.target.value)} aria-label="Simulation scenario">
          {data.simulation.scenarios.map((s) => <option key={s.id} value={s.id}>{s.id} · {s.title}</option>)}</select>{" "}
        · {data.simulation.events} recorded events · checks <strong style={{ color: data.simulation.passed ? OK : BAD }}>{data.simulation.passed ? "as expected" : "UNEXPECTED"}</strong></p>
      <PathTable p={data.simulation} source="SIMULATION" />
      <p className="small muted">{data.note}</p>
    </div>
  );
}
