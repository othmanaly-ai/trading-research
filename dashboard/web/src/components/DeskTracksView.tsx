import { useEffect, useMemo, useState } from "react";
import { useLiveJson } from "../useLiveJson";
import { etTime } from "./Overview";

// Scan board, research funnel, activity tape and readiness tracks (trading/dashboard/tracks.py via /api/desk-tracks).
// READ-ONLY and record-backed. The scan board shows operational data status only: no prices, no signals.

const STATUS_COLOR: Record<string, string> = {
  SUCCEEDED: "#14b8a6", MET: "#14b8a6", VERIFIED: "#14b8a6", IDLE: "#64748b", STALE: "#f97316", UNKNOWN: "#a855f7",
  FAILED: "#ef4444", MISSING: "#ef4444", "NOT MET": "#eab308", IMPLEMENTED_UNVERIFIED: "#eab308", OWNER_DECISION: "#a855f7",
  TESTED_OFFLINE: "#38bdf8",
};
const LANE_COLOR: Record<string, string> = {
  monitoring: "#22d3ee", operations: "#818cf8", "dry run": "#4ade80", "historical research": "#e879f9",
  "synthetic (offline drills)": "#fbbf24", broker: "#f87171",
};
type Link = { label: string; href: string };
interface Track { name: string; meaning: string; verdict: string; items: { id: string; requirement: string; status: string; label: string; decision: string | null }[] }
interface Payload {
  label: string; generated_utc: string;
  scan: { available: boolean; note: string; worker?: { state: string; heartbeat_utc: string; heartbeat_age_s: number | null };
    latest_report?: { session_date: string; version: number; finalized_utc: string; downtime_minutes: number; request_failures: number } | null;
    tiles: { symbol: string; feed?: string; status: string; why?: string; observed_utc: string; newest_bar_utc?: string | null;
      age_s?: number | null; evidence?: Link[];
      coverage?: { session_date: string; scheduled_minutes: number; received_minutes: number; received_on_time: number;
        received_by_catch_up: number; not_received: number; not_received_while_sip_had_a_bar: number;
        unresolved_anomalies: number; structural_defects: number } | null }[] };
  funnel: { stages: { stage: string; reached: number }[]; variants_evaluated_total: number; held_out_used: boolean; note: string;
    items: { id: string; kind: string; title?: string; stage: string; outcome: string; variants_evaluated?: number;
      refused_attempts?: number; spec?: string; status?: string; source: string; evidence: Link[] }[] };
  tape: { events: { id: string; lane: string; sources: string[]; kind: string; summary: string; event_utc: string;
    recorded_utc: string; observed_utc: string; evidence: Link[] }[]; lanes: string[];
    unavailable: { lane: string; status: string; why: string }[]; broker: string; max_events: number };
  tracks: { strategy: Track; execution: Track; authorization: Track; live: Track; live_readiness: string; strategy_status: string };
}

function Pill({ s }: { s: string }) {
  return <span className="cd-pill" style={{ borderColor: STATUS_COLOR[s] ?? "#64748b", color: STATUS_COLOR[s] ?? "#cbd5e1" }}>{s}</span>;
}

export default function DeskTracksView() {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => { if (!document.hidden) setTick((t) => t + 1); }, 30000);
    const onVis = () => { if (!document.hidden) setTick((t) => t + 1); };
    document.addEventListener("visibilitychange", onVis);
    return () => { clearInterval(id); document.removeEventListener("visibilitychange", onVis); };
  }, []);
  const { data, error } = useLiveJson<Payload>("/api/desk-tracks", tick);
  const [lanes, setLanes] = useState<Set<string> | null>(null);
  const [q, setQ] = useState("");
  const events = useMemo(() => (data?.tape.events ?? []).filter((e) => (!lanes || lanes.has(e.lane))
    && (!q.trim() || `${e.summary} ${e.kind} ${e.sources.join(" ")}`.toLowerCase().includes(q.trim().toLowerCase()))), [data, lanes, q]);

  if (error) return <p className={`panel ${error.includes("404") ? "warn" : "error"}`}>{error.includes("404")
    ? "This city server was started before this endpoint existed. It appears after the server's next planned restart (normal PowerShell)."
    : `Could not load: ${error}`}</p>;
  if (!data) return <p className="empty panel">Loading scan board, funnel and tape…</p>;
  const t = data.tracks;
  const maxReach = Math.max(1, ...data.funnel.stages.map((s) => s.reached));
  const allLanes = data.tape.lanes;

  return (
    <section className="dtracks" aria-label="Scan board, research funnel and activity tape">
      <p className="small muted">{data.label} · built {etTime(data.generated_utc)}</p>

      <h3>Readiness tracks <span className="small muted">judged separately</span></h3>
      <div className="dt-tracks">
        {[t.strategy, t.execution, t.authorization, t.live].map((tr) => (
          <div key={tr.name} className="dt-track">
            <h4>{tr.name} <Pill s={tr.verdict} /></h4>
            <p className="small">{tr.meaning}</p>
            <ul className="notes">{tr.items.map((i) => <li key={i.id} className="small"><strong>{i.id}</strong> {i.requirement} · <span style={{ color: STATUS_COLOR[i.status] }}>{i.label}</span>
              {i.decision ? ` (decision ${i.decision})` : ""}</li>)}</ul>
          </div>))}
      </div>
      <p className="small"><strong>{t.live_readiness}</strong> · strategy: <strong>{t.strategy_status}</strong></p>

      <h3>Market scan board <span className="small muted">operational data status · no prices · no signals</span></h3>
      {data.scan.worker && <p className="small">Data worker: {data.scan.worker.state} · heartbeat {etTime(data.scan.worker.heartbeat_utc)}
        ({data.scan.worker.heartbeat_age_s ?? "?"} s ago){data.scan.latest_report ? <> · latest finalized report {data.scan.latest_report.session_date} v{data.scan.latest_report.version}{" "}
        ({data.scan.latest_report.downtime_minutes} min downtime, {data.scan.latest_report.request_failures} request failures)</> : " · no finalized report"}</p>}
      <div className="dt-tiles">
        {data.scan.tiles.map((tile) => (
          <div key={tile.symbol} className="dt-tile" style={{ borderColor: STATUS_COLOR[tile.status] ?? "#334155" }}>
            <div className="dt-tile-head"><strong>{tile.symbol}</strong> <Pill s={tile.status} /></div>
            <p className="small">{tile.why ?? "—"}</p>
            <p className="small muted">observed {etTime(tile.observed_utc)}{tile.newest_bar_utc ? ` · newest bar ${etTime(tile.newest_bar_utc)}` : ""}</p>
            {tile.coverage ? (
              <dl className="small dt-dl">
                <dt>Session</dt><dd>{tile.coverage.session_date}</dd>
                <dt>Received</dt><dd>{tile.coverage.received_minutes} of {tile.coverage.scheduled_minutes} min</dd>
                <dt>On time / catch-up</dt><dd>{tile.coverage.received_on_time} / {tile.coverage.received_by_catch_up}</dd>
                <dt>Not received</dt><dd>{tile.coverage.not_received} ({tile.coverage.not_received_while_sip_had_a_bar} while SIP had a bar)</dd>
                <dt>Unresolved / defects</dt><dd>{tile.coverage.unresolved_anomalies} / {tile.coverage.structural_defects}</dd>
              </dl>) : <p className="small muted">no finalized report</p>}
            {(tile.evidence ?? []).map((e) => <a key={e.href} className="small" href={e.href} target="_blank" rel="noreferrer">{e.label}</a>)}
          </div>))}
      </div>
      <p className="small muted">{data.scan.note}</p>

      <h3>Research funnel <span className="small muted">{data.funnel.variants_evaluated_total} variants evaluated in total · held-out data used: {data.funnel.held_out_used ? "YES" : "never"}</span></h3>
      <div className="dt-funnel" role="list" aria-label="Research funnel stages">
        {data.funnel.stages.map((s) => (
          <div key={s.stage} className="dt-stage" role="listitem">
            <span className="small">{s.stage}</span>
            <span className="dt-bar"><span style={{ width: `${(100 * s.reached) / maxReach}%` }} /></span>
            <strong>{s.reached}</strong>
          </div>))}
      </div>
      <p className="small">{data.funnel.note}</p>
      <div className="scroll"><table className="q-table" aria-label="Research items">
        <thead><tr><th>Item</th><th>Kind</th><th>Furthest stage</th><th>Outcome</th><th>Variants</th><th>Source</th></tr></thead>
        <tbody>{data.funnel.items.map((i) => (
          <tr key={i.id}><td>{i.title ?? i.id}<div className="small muted">{i.spec ?? ""}</div></td><td className="small">{i.kind}</td>
            <td className="small">{i.stage}</td><td className="small">{i.outcome}{i.status === "status from document" ? " (status from document)" : ""}</td>
            <td>{i.variants_evaluated ?? "—"}{i.refused_attempts ? <span className="small muted"> · {i.refused_attempts} refused</span> : null}</td>
            <td className="small">{i.evidence[0] ? <a href={i.evidence[0].href} target="_blank" rel="noreferrer"><code>{i.source}</code></a> : <code>{i.source}</code>}</td></tr>))}</tbody>
      </table></div>

      <h3>Activity tape <span className="small muted">persisted events only · newest first · up to {data.tape.max_events}</span></h3>
      <div className="cd-filters">
        <label className="small">Search <input type="search" value={q} onChange={(e) => setQ(e.target.value)} /></label>
        {allLanes.map((l) => (
          <label key={l} className="small"><input type="checkbox" checked={!lanes || lanes.has(l)}
            onChange={(e) => setLanes((prev) => { const n = new Set(prev ?? allLanes); e.target.checked ? n.add(l) : n.delete(l); return n; })} />
            <span style={{ color: LANE_COLOR[l] }}>■</span> {l}</label>))}
      </div>
      {data.tape.unavailable.length > 0 && <ul className="notes">{data.tape.unavailable.map((u, i) =>
        <li key={i} className="small warn"><strong>{u.lane}: {u.status}</strong> · {u.why}</li>)}</ul>}
      <p className="small"><span style={{ color: LANE_COLOR.broker }}>■</span> <strong>broker</strong>: {data.tape.broker}</p>
      <div className="scroll"><table className="q-table" aria-label="Activity tape">
        <thead><tr><th>Event time (ET)</th><th>Lane</th><th>What</th><th>Source (provenance)</th><th>Recorded</th><th>Evidence</th></tr></thead>
        <tbody>{events.map((e) => (
          <tr key={e.id}><td className="small">{etTime(e.event_utc)}</td>
            <td className="small"><span style={{ color: LANE_COLOR[e.lane] }}>■</span> {e.lane}</td>
            <td className="small"><strong>{e.kind}</strong> · {e.summary}</td>
            <td className="small">{e.sources.join(" + ")}</td>
            <td className="small">{etTime(e.recorded_utc)}<div className="muted">seen {etTime(e.observed_utc)}</div></td>
            <td className="small">{e.evidence.map((x) => <a key={x.href} href={x.href} target="_blank" rel="noreferrer">report</a>)}</td></tr>))}</tbody>
      </table></div>
    </section>
  );
}
