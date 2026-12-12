import { useEffect, useState } from "react";
import { ArrowRightLeft, CheckCircle2, Clock, FileText, Lock, X } from "lucide-react";
import { api, when } from "../api.js";
import { Badge, Card, Empty, Loading, Notice } from "../components/ui.jsx";

const PRD_TONE = { draft: "neutral", in_review: "warning", approved: "success", rejected: "danger" };
const REQ_TONE = { agreed: "success", proposed: "info", conflicted: "warning", superseded: "neutral", withdrawn: "neutral", rejected: "danger" };
const APPROVAL_TONE = { pending: "warning", approved: "success", rejected: "danger", superseded: "neutral" };
const PRIORITY_TONE = { must: "danger", should: "warning", could: "neutral" };

// Values the agent could not establish are stored as "tbd": show them as an explicit open item, never blank.
const Val = ({ v }) => (v == null || v === "" ? <span className="muted">—</span>
  : String(v).trim().toLowerCase() === "tbd" ? <span className="tbd">TBD</span> : v);

export default function Prd({ caseId, token, title }) {
  const [data, setData] = useState(undefined);
  const [version, setVersion] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api(`/api/cases/${caseId}/prd`, { token }).then(setData)
      .catch((e) => (e.message.includes("no PRD") ? setData(null) : setError(e.message)));
  }, [caseId, token]);
  const open = (v) => api(`/api/cases/${caseId}/prd/versions/${v}`, { token }).then(setVersion).catch((e) => setError(e.message));

  if (error) return <Notice tone="error">Could not load the PRD: {error}</Notice>;
  if (data === undefined) return <div className="card"><Loading rows={8} label="Loading PRD" /></div>;
  if (data === null) {
    return (
      <div className="card"><Empty icon={FileText} title="No PRD for this case" data-testid="no-prd">
        This case has no PRD (only product requirements get one). Bugs and configuration issues are handled by investigation instead.
      </Empty></div>
    );
  }
  const { prd, sections: s, requirements, conflicts, versions, approvals } = data;
  let n = 0;
  const H = ({ children }) => <h2><span className="n">{String(++n).padStart(2, "0")}</span>{children}</h2>;
  const latest = versions[versions.length - 1];

  return (
    <div className="prd-layout" data-testid="prd">
      <article className="card doc">
        <div className="doc-kicker"><FileText size={13} />Product requirements document<span className="sep" />case #{caseId}</div>
        <h1>{(title || "").replace(/^\[Replay demo\]\s*/, "") || firstSentence(s.problem_statement) || "Product requirements"}</h1>
        <div className="doc-meta">
          <div><span className="k">Version</span><b className="num">v<span data-testid="prd-version">{prd.current_version}</span></b></div>
          <div><span className="k">Status</span><Badge tone={PRD_TONE[prd.status] || "neutral"} dot data-testid="prd-status">{prd.status.replaceAll("_", " ")}</Badge></div>
          <div><span className="k">Approved version</span><b>{prd.approved_version ? `v${prd.approved_version}` : "none yet"}</b></div>
          {latest && <div><span className="k">Last change</span>{latest.created_by} · {when(latest.created_at)}</div>}
        </div>

        {s.problem_statement && <section className="doc-section"><H>Problem</H><p className="prose">{s.problem_statement}</p></section>}
        {s.business_impact && <section className="doc-section"><H>Business impact</H><p className="prose">{s.business_impact}</p></section>}
        {s.current_baseline && <section className="doc-section"><H>Current baseline</H><p className="prose"><Val v={s.current_baseline} /></p></section>}
        {s.affected_users?.length > 0 && <section className="doc-section"><H>Affected users</H>
          <div className="row wrap">{s.affected_users.map((u, i) => <Badge key={i}>{u}</Badge>)}</div></section>}
        {s.proposed_solution && <section className="doc-section"><H>Proposed solution</H><p className="prose">{s.proposed_solution}</p></section>}

        <section className="doc-section"><H>Requirements</H>
          {requirements.length === 0 ? <p className="muted">No requirements recorded yet.</p> : (
            <div className="table-wrap"><table className="table" data-testid="requirements">
              <thead><tr><th>Key</th><th>Requirement</th><th>Priority</th><th>Status</th><th>Requested by</th></tr></thead>
              <tbody>{requirements.map((r) => (
                <tr key={r.id}>
                  <td className="req-key">{r.item_key}</td>
                  <td className="wrap-cell"><div style={{ fontWeight: 500 }}>{r.text}</div>
                    {r.rationale && <div className="small" style={{ marginTop: 3 }}>{r.rationale}</div>}</td>
                  <td><Badge tone={PRIORITY_TONE[r.priority] || "neutral"}>{r.priority}</Badge></td>
                  <td><Badge tone={REQ_TONE[r.status] || "neutral"} dot>{r.status}</Badge>{r.status === "agreed" && <Lock size={12} className="muted" style={{ marginLeft: 6, verticalAlign: -1 }} aria-label="locked" />}</td>
                  <td className="nowrap">{r.source_name || <span className="muted">—</span>}</td>
                </tr>))}</tbody>
            </table></div>
          )}
        </section>

        {s.acceptance_criteria?.length > 0 && <section className="doc-section"><H>Acceptance criteria</H>
          <div className="ac">{s.acceptance_criteria.map((ac) => (
            <div key={ac.id} className="ac-item"><span className="k">{ac.id}</span>
              <div><em>Given</em>{ac.given}, <em>when</em>{ac.when}, <em>then</em>{ac.then}</div></div>))}</div></section>}

        {s.success_metrics?.length > 0 && <section className="doc-section"><H>Success metrics</H>
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Metric</th><th>Baseline</th><th>Target</th><th>Target source</th><th>Measurement</th></tr></thead>
            <tbody>{s.success_metrics.map((m, i) => (
              <tr key={i}><td style={{ fontWeight: 500 }}>{m.name}</td><td className="wrap-cell"><Val v={m.baseline} /></td><td><Val v={m.target} /></td>
                <td><Val v={m.target_source} /></td><td className="wrap-cell"><Val v={m.measurement} /></td></tr>))}</tbody>
          </table></div>
          {s.success_metrics.some((m) => String(m.target).toLowerCase() === "tbd") &&
            <p className="small" style={{ marginTop: 8 }}>TBD targets were not stated by a stakeholder; the agent is not allowed to invent them.</p>}
        </section>}

        {s.alternatives?.length > 0 && <section className="doc-section"><H>Alternatives considered</H>
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Option</th><th>Pros</th><th>Cons</th><th>Decision</th></tr></thead>
            <tbody>{s.alternatives.map((a, i) => (
              <tr key={i}><td style={{ fontWeight: 500 }} className="wrap-cell">{a.option}</td><td className="wrap-cell">{a.pros}</td>
                <td className="wrap-cell">{a.cons}</td><td><Badge tone={a.decision === "chosen" ? "success" : "neutral"}>{a.decision}</Badge></td></tr>))}</tbody>
          </table></div></section>}

        {s.edge_cases?.length > 0 && <section className="doc-section"><H>Edge cases</H>
          <ul className="prose">{s.edge_cases.map((x, i) => <li key={i}>{x}</li>)}</ul></section>}
        {s.existing_capabilities?.length > 0 && <section className="doc-section"><H>Existing capabilities</H>
          <ul className="prose">{s.existing_capabilities.map((x, i) => <li key={i}>{x}</li>)}</ul></section>}
        {s.open_questions?.length > 0 && <section className="doc-section"><H>Open questions</H>
          <ul className="prose">{s.open_questions.map((x, i) => <li key={i}>{x}</li>)}</ul></section>}

        {conflicts.length > 0 && <section className="doc-section"><H>Stakeholder conflicts</H>
          <div className="stack">{conflicts.map((c) => <ConflictCard key={c.proposed.id} c={c} />)}</div></section>}
      </article>

      <aside className="stack">
        <Card title="Version history" bodyClass="tight" hint={`${versions.length}`}>
          <div className="versions" data-testid="prd-versions">
            {[...versions].reverse().map((v) => (
              <div key={v.version} className={`version ${v.version === prd.current_version ? "current" : ""}`}>
                <span className="vn">v{v.version}</span>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div className="vs">{v.change_summary}</div>
                  <div className="vm">{v.created_by} · {when(v.created_at)}</div>
                  <button className="link" style={{ marginTop: 4, fontSize: 12 }} data-testid={`open-version-${v.version}`} onClick={() => open(v.version)}>
                    View snapshot</button>
                </div>
              </div>
            ))}
          </div>
        </Card>
        <Card title="Approvals" bodyClass="tight">
          {approvals.length === 0 ? <Empty compact icon={Clock} title="Not submitted yet" /> : (
            <div className="list">{approvals.map((a) => (
              <div key={a.id} className="list-item">
                <div className="li-main"><div className="row"><span className="li-title">#{a.id} · v{a.target_version}</span>
                  <span className="spacer" /><Badge tone={APPROVAL_TONE[a.status] || "neutral"} dot>{a.status}</Badge></div>
                  {a.comment && <div className="li-sub">“{a.comment}”</div>}</div>
              </div>))}</div>
          )}
        </Card>
      </aside>

      {version && (
        <section className="card" style={{ gridColumn: "1 / -1" }}>
          <header className="card-head"><FileText size={15} className="muted" /><h2>Snapshot v{version.version}</h2>
            <span className="hint">Exactly as stored when this version was saved</span>
            <div className="right"><button className="btn ghost sm" onClick={() => setVersion(null)} aria-label="Close snapshot"><X />Close</button></div></header>
          <pre className="snapshot" data-testid="version-md">{version.content_md}</pre>
        </section>
      )}
    </div>
  );
}

function firstSentence(text) {
  if (!text) return "";
  const s = text.split(/(?<=\.)\s/)[0];
  return s.length > 90 ? "" : s.replace(/\.$/, "");
}

export function ConflictCard({ c }) {
  const d = c.decision;
  return (
    <div className="conflict" data-testid="conflict-card">
      <div className="conflict-cols">
        <div className="conflict-col">
          <div className="lbl"><Lock />Original {c.item_key} · {c.original.status}</div>
          <div className="txt">{c.original.text}</div>
          <div className="by">Requested by {c.original.requested_by || "—"}<br />Why: {c.original.rationale || "not recorded"}</div>
        </div>
        <div className="conflict-col proposed">
          <div className="lbl"><ArrowRightLeft />Proposed change · {c.proposed.status}</div>
          <div className="txt">{c.proposed.text}</div>
          <div className="by">Requested by {c.proposed.requested_by || "—"}<br />Why: {c.proposed.rationale}</div>
        </div>
      </div>
      <div className="conflict-decision">
        {d && d.status !== "pending" ? <><CheckCircle2 style={{ color: "var(--accent)" }} />Decision: <b>{d.status}</b>{d.decided_by ? ` by ${d.decided_by}` : ""}
          {d.comment ? <span>— “{d.comment}”</span> : ""}</>
          : <><Clock />No decision yet — a PM other than the change's author decides.</>}
      </div>
    </div>
  );
}
