import { useEffect, useState } from "react";
import { Activity, Bot, Check, Wrench, X } from "lucide-react";
import { api, when } from "../api.js";
import { Badge, Empty, Loading, Notice } from "../components/ui.jsx";

// Every model call and tool call of the agent, with the stored (sanitized) structured result.
export default function Trace({ caseId, token }) {
  const [steps, setSteps] = useState(null);
  const [open, setOpen] = useState(null);
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState(null);
  useEffect(() => { api(`/api/cases/${caseId}/trace`, { token }).then(setSteps).catch((e) => setError(e.message)); }, [caseId, token]);
  if (error) return <Notice tone="error">Could not load the trace: {error}</Notice>;
  if (!steps) return <div className="card"><Loading rows={6} label="Loading trace" /></div>;
  if (steps.length === 0) return <div className="card"><Empty icon={Activity} title="The agent has not run on this case yet." /></div>;

  const llm = steps.filter((s) => s.kind === "llm");
  const tokens = llm.reduce((n, s) => n + (s.input_tokens || 0) + (s.output_tokens || 0), 0);
  const cost = llm.reduce((n, s) => n + (s.cost_usd || 0), 0);
  const evidence = steps.filter((s) => s.evidence_ref).length;
  const failed = steps.filter((s) => !s.ok).length;
  const shown = steps.filter((s) => filter === "all" || (filter === "tools" && s.kind !== "llm")
    || (filter === "evidence" && s.evidence_ref) || (filter === "failed" && !s.ok));
  const sel = steps.find((x) => x.id === open);

  return (
    <div data-testid="trace" className="stack">
      <section className="card">
        <div className="stat-row" style={{ gridTemplateColumns: "repeat(5, 1fr)", borderBottom: 0 }}>
          <div className="stat"><div className="k">Model calls</div><div className="v">{llm.length}</div></div>
          <div className="stat"><div className="k">Tool calls</div><div className="v">{steps.length - llm.length}</div></div>
          <div className="stat"><div className="k">Evidence</div><div className="v">{evidence}</div></div>
          <div className="stat"><div className="k">Tokens</div><div className="v">{tokens.toLocaleString("en-IN")}</div></div>
          <div className="stat"><div className="k">Cost</div><div className="v">${cost.toFixed(4)}</div></div>
        </div>
      </section>
      <div className={`trace-layout ${sel ? "with-detail" : ""}`}>
        <section className="card" style={{ minWidth: 0 }}>
          <div className="toolbar">
            <div className="seg" role="group" aria-label="Step filter">
              {[["all", "All steps", steps.length], ["tools", "Tool calls", steps.length - llm.length], ["evidence", "Evidence", evidence], ["failed", "Failed", failed]].map(([k, l, c]) => (
                <button key={k} className={filter === k ? "active" : ""} onClick={() => setFilter(k)}>{l}<span className="c">{c}</span></button>))}
            </div>
            <span className="count">Click a step for arguments and the stored result</span>
          </div>
          {shown.length === 0 ? <Empty compact title="No steps in this view" /> : (
            <div className="table-wrap"><table className="table">
              <thead><tr><th>#</th>{!sel && <th>Turn · step</th>}<th>Call</th><th>Evidence</th><th /><th>Summary</th>{!sel && <th>When</th>}</tr></thead>
              <tbody>{shown.map((s) => (
                <tr key={s.id} className={`clickable ${s.ok ? "" : "failed-row"} ${open === s.id ? "selected" : ""}`} tabIndex={0}
                    onClick={() => setOpen(open === s.id ? null : s.id)} onKeyDown={(e) => e.key === "Enter" && setOpen(open === s.id ? null : s.id)}
                    data-testid={`step-${s.id}`}>
                  <td className="id">{s.id}</td>
                  {!sel && <td className="mono muted nowrap">{s.turn_id.slice(0, 6)} · {s.step_no}</td>}
                  <td className="nowrap"><span className="kind">{s.kind === "llm" ? <Bot /> : <Wrench />}
                    <span className={s.kind === "llm" ? "" : "mono"} style={{ color: "var(--text)" }}>{s.tool_name || s.model}</span></span></td>
                  <td>{s.evidence_ref && <Badge tone="success" className="mono pill evidence">{s.evidence_ref}</Badge>}</td>
                  <td><span className={`ok-mark ${s.ok ? "ok" : "bad"}`} title={s.ok ? "succeeded" : "failed"}>{s.ok ? <Check /> : <X />}</span></td>
                  <td className="wrap-cell" style={{ minWidth: 240, maxWidth: 460 }}>
                    {s.ok ? <>{s.reason && <div className="small">{s.reason}</div>}<div className="clamp-2">{s.result_excerpt || ""}</div></>
                      : <div style={{ color: "var(--danger)" }} className="clamp-2">{s.error}</div>}
                  </td>
                  {!sel && <td className="nowrap muted">{when(s.created_at)}</td>}
                </tr>
              ))}</tbody>
            </table></div>
          )}
        </section>
        {sel && (
          <section className="card sticky">
            <header className="card-head">
              <h2>Step {sel.id}</h2><span className="hint mono">{sel.tool_name || sel.model}</span>
              <div className="right"><button className="btn ghost sm" onClick={() => setOpen(null)} aria-label="Close details"><X /></button></div>
            </header>
            <div className="card-body" style={{ paddingBottom: 12 }}>
              <dl className="dl" style={{ gridTemplateColumns: "84px 1fr" }}>
                <dt>Result</dt><dd>{sel.ok ? <Badge tone="success" dot>succeeded</Badge> : <Badge tone="danger" dot>failed</Badge>}</dd>
                {sel.evidence_ref && <><dt>Evidence</dt><dd><Badge tone="success" className="mono">{sel.evidence_ref}</Badge></dd></>}
                {sel.kind === "llm" && <><dt>Tokens</dt><dd className="num">{(sel.input_tokens || 0) + (sel.output_tokens || 0)}</dd></>}
                <dt>When</dt><dd>{when(sel.created_at)}</dd>
              </dl>
            </div>
            <pre className="detail-pre" data-testid="step-detail">{JSON.stringify({ args: sel.args, result: sel.result, error: sel.error }, null, 2)}</pre>
          </section>
        )}
      </div>
    </div>
  );
}
