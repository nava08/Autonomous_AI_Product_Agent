import { useEffect, useState } from "react";
import { api, when } from "../api.js";

export default function Prd({ caseId, token }) {
  const [data, setData] = useState(undefined);
  const [version, setVersion] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api(`/api/cases/${caseId}/prd`, { token }).then(setData)
      .catch((e) => (e.message.includes("no PRD") ? setData(null) : setError(e.message)));
  }, [caseId, token]);
  const open = (v) => api(`/api/cases/${caseId}/prd/versions/${v}`, { token }).then(setVersion).catch((e) => setError(e.message));

  if (error) return <p className="error">{error}</p>;
  if (data === undefined) return <p>Loading…</p>;
  if (data === null) return <p className="muted" data-testid="no-prd">This case has no PRD (only product requirements get one).</p>;
  const { prd, sections: s, requirements, conflicts, versions, approvals } = data;

  return (
    <div data-testid="prd">
      <p className="facts">
        <span>Version <b data-testid="prd-version">{prd.current_version}</b></span>
        <span>Status <b data-testid="prd-status">{prd.status}</b></span>
        <span>Approved version: <b>{prd.approved_version ?? "none"}</b></span>
      </p>
      <Section title="Problem" text={s.problem_statement} />
      <Section title="Business impact" text={s.business_impact} />
      <Section title="Current baseline" text={s.current_baseline} />
      <Section title="Proposed solution" text={s.proposed_solution} />
      <List title="Affected users" items={s.affected_users} />

      <h3>Requirements</h3>
      <table className="grid" data-testid="requirements">
        <thead><tr><th>Key</th><th>Priority</th><th>Requirement</th><th>Status</th><th>Requested by</th><th>Rationale</th></tr></thead>
        <tbody>{requirements.map((r) => (
          <tr key={r.id}><td>{r.item_key}</td><td>{r.priority}</td><td>{r.text}</td>
            <td><span className={`pill ${r.status}`}>{r.status}</span></td><td>{r.source_name || "—"}</td><td>{r.rationale || "—"}</td></tr>
        ))}</tbody>
      </table>

      {s.alternatives?.length > 0 && (<>
        <h3>Alternatives considered</h3>
        <table className="grid"><thead><tr><th>Option</th><th>Pros</th><th>Cons</th><th>Decision</th></tr></thead>
          <tbody>{s.alternatives.map((a, i) => <tr key={i}><td>{a.option}</td><td>{a.pros}</td><td>{a.cons}</td><td>{a.decision}</td></tr>)}</tbody>
        </table></>)}
      {s.acceptance_criteria?.length > 0 && (<>
        <h3>Acceptance criteria</h3>
        <ul>{s.acceptance_criteria.map((ac) => <li key={ac.id}><b>{ac.id}</b>: Given {ac.given}, when {ac.when}, then {ac.then}</li>)}</ul></>)}
      {s.success_metrics?.length > 0 && (<>
        <h3>Success metrics</h3>
        <table className="grid"><thead><tr><th>Metric</th><th>Baseline</th><th>Target</th><th>Target source</th><th>Measurement</th></tr></thead>
          <tbody>{s.success_metrics.map((m, i) => <tr key={i}><td>{m.name}</td><td>{m.baseline}</td><td>{m.target}</td><td>{m.target_source}</td><td>{m.measurement}</td></tr>)}</tbody>
        </table></>)}
      <List title="Edge cases" items={s.edge_cases} />
      <List title="Open questions" items={s.open_questions} />

      {conflicts.length > 0 && (<>
        <h3>Stakeholder conflicts</h3>
        {conflicts.map((c) => <ConflictCard key={c.proposed.id} c={c} />)}</>)}

      <h3>Version history</h3>
      <table className="grid" data-testid="prd-versions">
        <thead><tr><th>Version</th><th>Change</th><th>By</th><th>When</th><th /></tr></thead>
        <tbody>{versions.map((v) => (
          <tr key={v.version}><td>v{v.version}</td><td>{v.change_summary}</td><td>{v.created_by}</td><td>{when(v.created_at)}</td>
            <td><button className="link" data-testid={`open-version-${v.version}`} onClick={() => open(v.version)}>view</button></td></tr>
        ))}</tbody>
      </table>
      <h3>Approvals</h3>
      <ul>{approvals.map((a) => <li key={a.id}>#{a.id} for v{a.target_version}: <b>{a.status}</b>{a.comment ? ` — ${a.comment}` : ""}</li>)}</ul>
      {version && (<div className="panel"><h3>Snapshot v{version.version}</h3><pre data-testid="version-md">{version.content_md}</pre></div>)}
    </div>
  );
}

export function ConflictCard({ c }) {
  return (
    <div className="conflict" data-testid="conflict-card">
      <div><h4>Original {c.item_key}</h4><p>{c.original.text}</p>
        <p className="small">by {c.original.requested_by || "—"} · {c.original.status}<br />Why: {c.original.rationale || "not recorded"}</p></div>
      <div><h4>Proposed change</h4><p>{c.proposed.text}</p>
        <p className="small">by {c.proposed.requested_by || "—"} · {c.proposed.status}<br />Why: {c.proposed.rationale}</p></div>
      <div className="decision">{c.decision ? <>Decision: <b>{c.decision.status}</b>{c.decision.decided_by ? ` by ${c.decision.decided_by}` : ""}
        {c.decision.comment ? ` — "${c.decision.comment}"` : ""}</> : "No decision yet"}</div>
    </div>
  );
}

const Section = ({ title, text }) => (text ? <><h3>{title}</h3><p>{text}</p></> : null);
const List = ({ title, items }) => (items?.length ? <><h3>{title}</h3><ul>{items.map((x, i) => <li key={i}>{x}</li>)}</ul></> : null);
