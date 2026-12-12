import { useEffect, useState } from "react";
import { api, can, when } from "../api.js";
import Prd from "./Prd.jsx";
import Trace from "./Trace.jsx";
import Tickets from "./Tickets.jsx";

export default function CaseDetail({ user, users, token, go, caseId, initialTab, initialAgent }) {
  const [data, setData] = useState(null);
  const [tab, setTab] = useState(initialTab || "conversation");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(initialAgent ? agentNotice(initialAgent) : null);
  const [error, setError] = useState(null);

  const load = () => api(`/api/cases/${caseId}`, { token }).then(setData).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [caseId, token]);

  const run = async (fn) => {
    setBusy(true); setError(null); setNotice(null);
    try {
      const res = await fn();
      if (res?.agent) setNotice(agentNotice(res.agent));
      await load();
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const send = (e) => {
    e.preventDefault();
    run(async () => {
      const res = await api(`/api/cases/${caseId}/messages`, { method: "POST", token, body: { content: message } });
      setMessage("");
      return res;
    });
  };
  const retry = () => run(() => api(`/api/cases/${caseId}/agent/retry`, { method: "POST", token }));

  if (error && !data) return <p className="error">{error}</p>;
  if (!data) return <p>Loading…</p>;
  const c = data.case;
  const isOwner = c.requester_id === user.id;
  const nameOf = (id) => users.find((u) => u.id === id)?.name || "user";
  const tabs = [["conversation", "Conversation"], ["prd", "PRD"]];
  if (can.seeStaffViews(user)) tabs.push(["tickets", "Tickets"], ["trace", "Agent trace & evidence"]);

  return (
    <section>
      <button className="link" onClick={() => go({ page: "cases" })}>← All cases</button>
      <h2 data-testid="case-title">#{c.id} {c.title}</h2>
      <div className="facts">
        <span>Status: <span className={`pill ${c.status}`} data-testid="case-status">{c.status.replaceAll("_", " ")}</span></span>
        <span>Category: <b data-testid="case-category">{c.category || "unclassified"}</b></span>
        <span>Raised by: {nameOf(c.requester_id)}</span>
        <span>Agent: <b data-testid="agent-status" className={c.agent_status === "failed" ? "error" : ""}>{c.agent_status}</b></span>
        {["failed", "pending"].includes(c.agent_status) && (
          <button data-testid="retry-agent" onClick={retry} disabled={busy}>Retry agent</button>
        )}
      </div>
      {c.agent_error && <p className="error small" data-testid="agent-error">Last agent error: {c.agent_error}</p>}
      {notice && <p className="notice" data-testid="agent-notice">{notice}</p>}
      {error && <p className="error">{error}</p>}

      <div className="tabs">
        {tabs.map(([k, label]) => (
          <button key={k} data-testid={`tab-${k}`} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>

      {tab === "conversation" && (
        <div>
          <ol className="chat" data-testid="chat">
            {data.messages.map((m) => (
              <li key={m.id} className={m.author_type}>
                <div className="meta">{m.author_type === "agent" ? "Agent" : nameOf(m.author_id)} · {when(m.created_at)}</div>
                <div className="bubble">{m.content}</div>
              </li>
            ))}
          </ol>
          {c.status !== "closed" && (
            <form className="composer" onSubmit={send}>
              <textarea data-testid="message-text" rows={2} value={message} placeholder="Reply to the agent…"
                        onChange={(e) => setMessage(e.target.value)} />
              <button data-testid="message-send" disabled={busy || !message.trim()}>{busy ? "Agent is working…" : "Send"}</button>
            </form>
          )}
          {isOwner && <Validation caseRow={c} token={token} run={run} busy={busy} />}
        </div>
      )}
      {tab === "prd" && <Prd caseId={caseId} token={token} />}
      {tab === "tickets" && <Tickets user={user} token={token} caseId={caseId} />}
      {tab === "trace" && <Trace caseId={caseId} token={token} />}
    </section>
  );
}

function agentNotice(agent) {
  if (agent.status === "completed") return "Agent replied.";
  if (agent.status === "escalated") return `Escalated to an engineer: ${agent.error}`;
  if (agent.status === "busy") return agent.error;
  if (agent.status === "failed") return `Agent could not run (${agent.error}). Your input is saved; use Retry agent.`;
  return `Agent: ${agent.status}`;
}

function Validation({ caseRow, token, run, busy }) {
  const [explanation, setExplanation] = useState("");
  const act = (action) => run(() => api(`/api/cases/${caseRow.id}/validation`,
    { method: "POST", token, body: { action, explanation } }));
  if (caseRow.status === "awaiting_validation") {
    return (
      <div className="panel" data-testid="validation-panel">
        <h3>Did this solve your problem?</h3>
        <button data-testid="confirm-resolved" disabled={busy} onClick={() => act("confirm_resolved")}>Yes, resolved</button>
        <textarea data-testid="validation-explanation" rows={2} placeholder="If not, what is still wrong?"
                  value={explanation} onChange={(e) => setExplanation(e.target.value)} />
        <button data-testid="report-unresolved" disabled={busy || explanation.trim().length < 10}
                onClick={() => act("report_unresolved")}>Still not solved</button>
      </div>
    );
  }
  if (caseRow.status === "closed") {
    return (
      <div className="panel" data-testid="reopen-panel">
        <h3>Problem came back?</h3>
        <textarea data-testid="reopen-explanation" rows={2} placeholder="Explain what is happening now"
                  value={explanation} onChange={(e) => setExplanation(e.target.value)} />
        <button data-testid="reopen" disabled={busy || explanation.trim().length < 10} onClick={() => act("reopen")}>Reopen case</button>
      </div>
    );
  }
  return null;
}
