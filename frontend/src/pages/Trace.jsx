import { useEffect, useState } from "react";
import { api, when } from "../api.js";

// Every model call and tool call of the agent, with the stored (sanitized) structured result.
export default function Trace({ caseId, token }) {
  const [steps, setSteps] = useState(null);
  const [open, setOpen] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api(`/api/cases/${caseId}/trace`, { token }).then(setSteps).catch((e) => setError(e.message)); }, [caseId, token]);
  if (error) return <p className="error">{error}</p>;
  if (!steps) return <p>Loading…</p>;
  if (steps.length === 0) return <p className="muted">The agent has not run on this case yet.</p>;
  const llm = steps.filter((s) => s.kind === "llm");
  const tokens = llm.reduce((n, s) => n + (s.input_tokens || 0) + (s.output_tokens || 0), 0);
  const cost = llm.reduce((n, s) => n + (s.cost_usd || 0), 0);

  return (
    <div data-testid="trace">
      <p className="facts"><span>{llm.length} model calls</span><span>{steps.length - llm.length} tool calls</span>
        <span>{tokens} tokens</span><span>${cost.toFixed(4)}</span></p>
      <table className="grid">
        <thead><tr><th>#</th><th>Turn/step</th><th>Kind</th><th>Tool</th><th>Evidence</th><th>OK</th><th>Summary</th><th>When</th></tr></thead>
        <tbody>{steps.map((s) => (
          <tr key={s.id} className={`clickable ${s.ok ? "" : "failed-row"}`} onClick={() => setOpen(open === s.id ? null : s.id)}
              data-testid={`step-${s.id}`}>
            <td>{s.id}</td><td>{s.turn_id.slice(0, 6)}/{s.step_no}</td><td>{s.kind}</td><td>{s.tool_name || s.model}</td>
            <td>{s.evidence_ref && <span className="pill evidence">{s.evidence_ref}</span>}</td>
            <td>{s.ok ? "✓" : "✗"}</td>
            <td>{s.ok ? (s.reason ? `${s.reason} → ` : "") + (s.result_excerpt || "") : s.error}</td><td>{when(s.created_at)}</td>
          </tr>
        ))}</tbody>
      </table>
      {open && (() => {
        const s = steps.find((x) => x.id === open);
        return <div className="panel"><h3>Step {s.id} details</h3>
          <pre data-testid="step-detail">{JSON.stringify({ args: s.args, result: s.result, error: s.error }, null, 2)}</pre></div>;
      })()}
    </div>
  );
}
