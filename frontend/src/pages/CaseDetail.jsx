import { useEffect, useState } from "react";
import {
  Activity, ArrowLeft, ArrowRight, CheckCircle2, FileText, MessageSquare, RefreshCw, RotateCcw, Send, Ticket, XCircle,
} from "lucide-react";
import { api, can, when } from "../api.js";
import {
  Avatar, Badge, Button, Card, Empty, Loading, Notice, Priority, Spinner, StatusBadge, Tabs, ago, priorityOf,
} from "../components/ui.jsx";
import { AgentState } from "./Cases.jsx";
import Prd from "./Prd.jsx";
import Trace from "./Trace.jsx";
import Tickets from "./Tickets.jsx";

export default function CaseDetail({ user, users, token, go, caseId, initialTab, initialAgent, refreshCounts }) {
  const [data, setData] = useState(null);
  const [tab, setTab] = useState(initialTab || "conversation");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(initialAgent ? agentNotice(initialAgent) : null);
  const [error, setError] = useState(null);
  const [rev, setRev] = useState(0);              // bumps after every action so side panels reload
  const staff = can.seeStaffViews(user);

  const load = () => api(`/api/cases/${caseId}`, { token }).then(setData).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [caseId, token]);

  const run = async (fn) => {
    setBusy(true); setError(null); setNotice(null);
    try {
      const res = await fn();
      if (res?.agent) setNotice(agentNotice(res.agent));
      await load();
      setRev((r) => r + 1);
      refreshCounts?.();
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

  const back = <button className="link back" onClick={() => go({ page: "cases" })}><ArrowLeft />All cases</button>;
  if (error && !data) return <div className="stack">{back}<Notice tone="error">Could not open case #{caseId}: {error}</Notice></div>;
  if (!data) return <div className="stack">{back}<div className="card"><Loading rows={6} /></div></div>;

  const c = data.case;
  const isOwner = c.requester_id === user.id;
  const nameOf = (id) => users.find((u) => u.id === id)?.name || "user";
  const tabs = [{ key: "conversation", label: "Conversation", icon: MessageSquare, count: data.messages.length },
                { key: "prd", label: "PRD", icon: FileText }];
  if (staff) tabs.push({ key: "tickets", label: "Tickets", icon: Ticket }, { key: "trace", label: "Agent trace & evidence", icon: Activity });
  const canRetry = ["failed", "pending"].includes(c.agent_status);
  const wide = tab === "prd" || tab === "trace";

  return (
    <div>
      <div className="case-head">
        {back}
        <h1 data-testid="case-title"><span className="case-id">#{c.id}</span>{c.title}</h1>
        <div className="meta-line">
          <StatusBadge status={c.status} data-testid="case-status" />
          <span className="sep" /><Priority level={priorityOf(c)} />
          <span className="sep" />Raised by {nameOf(c.requester_id)}
          <span className="sep" /><span title={when(c.created_at)}>opened {ago(c.created_at)}</span>
        </div>
      </div>

      <div className="stack" style={{ marginBottom: (notice || error || c.agent_error) ? 16 : 0 }}>
        {c.agent_error && <Notice tone="error" data-testid="agent-error">Last agent error: {c.agent_error}</Notice>}
        {notice && <Notice tone={notice.tone} data-testid="agent-notice" onClose={() => setNotice(null)}>{notice.text}</Notice>}
        {error && <Notice tone="error" onClose={() => setError(null)}>{error}</Notice>}
      </div>

      {/* Document-like tabs (PRD, trace) get the full width; conversation and tickets keep the details rail. */}
      <div className={wide ? "" : "grid-2"}>
        <div style={{ minWidth: 0 }}>
          <Tabs tabs={tabs} value={tab} onChange={setTab} />
          {tab === "conversation" && (
            <div className="stack">
              <section className="card">
                <ol className="thread" data-testid="chat">
                  {data.messages.map((m) => {
                    const agent = m.author_type === "agent";
                    const name = agent ? "CredResolve agent" : m.author_type === "user" ? nameOf(m.author_id) : m.author_type;
                    return (
                      <li key={m.id} className={`msg ${m.author_type}`}>
                        <Avatar agent={agent} name={name} seed={m.author_id} />
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div className="msg-meta"><span className="author">{name}</span>
                            {agent && <Badge tone="plain" className="mono" style={{ height: 18, fontSize: 10.5 }}>agent</Badge>}
                            <span title={when(m.created_at)}>{when(m.created_at)}</span></div>
                          <div className="msg-body">{m.content}</div>
                        </div>
                      </li>
                    );
                  })}
                  {data.messages.length === 0 && <li><Empty compact icon={MessageSquare} title="No messages yet" /></li>}
                </ol>
                {busy && <div className="working"><Spinner />The agent is working on this case…</div>}
                {c.status !== "closed" && (
                  <form className="composer" onSubmit={send}>
                    <textarea className="textarea" data-testid="message-text" rows={2} value={message}
                              placeholder={staff && !isOwner ? "Add context or a decision for the agent…" : "Reply to the agent…"}
                              onChange={(e) => setMessage(e.target.value)}
                              onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && message.trim()) send(e); }} />
                    <div className="composer-row">
                      <span className="hint">The agent replies in this thread. Ctrl / ⌘ + Enter to send.</span>
                      <span className="spacer" />
                      <Button variant="primary" icon={Send} busy={busy} data-testid="message-send" disabled={busy || !message.trim()}>
                        {busy ? "Agent is working…" : "Send"}
                      </Button>
                    </div>
                  </form>
                )}
              </section>
              {isOwner && <Validation caseRow={c} token={token} run={run} busy={busy} />}
            </div>
          )}
          {tab === "prd" && <Prd caseId={caseId} token={token} title={c.title} />}
          {tab === "tickets" && <Tickets user={user} users={users} token={token} caseId={caseId} />}
          {tab === "trace" && <Trace caseId={caseId} token={token} key={rev} />}
        </div>

        {!wide && <aside className="stack">
          <Card title="Details">
            <dl className="dl">
              <dt>Status</dt><dd><StatusBadge status={c.status} /></dd>
              <dt>Category</dt>
              <dd><span data-testid="case-category" style={{ textTransform: "capitalize", fontWeight: 500 }}>{c.category || "unclassified"}</span>
                {c.confidence != null && <span className="conf">{Math.round(c.confidence * 100)}% confidence</span>}</dd>
              <dt>Priority</dt><dd><Priority level={priorityOf(c)} /></dd>
              <dt>Requester</dt><dd><span className="who-inline"><Avatar size="sm" name={nameOf(c.requester_id)} seed={c.requester_id} />{nameOf(c.requester_id)}</span></dd>
              {c.duplicate_of && <><dt>Duplicate of</dt><dd><button className="link" onClick={() => go({ page: "case", caseId: c.duplicate_of })}>#{c.duplicate_of}</button></dd></>}
              <dt>Agent</dt><dd><AgentState c={c} testid="agent-status" /></dd>
              <dt>Opened</dt><dd>{when(c.created_at)}</dd>
              <dt>Updated</dt><dd>{when(c.updated_at)}</dd>
            </dl>
            {canRetry && (
              <Button icon={RefreshCw} busy={busy} data-testid="retry-agent" onClick={retry} disabled={busy}
                      style={{ width: "100%", marginTop: 16 }}>Retry agent</Button>
            )}
          </Card>
          {staff && <AgentActivity caseId={caseId} token={token} rev={rev} openTrace={() => setTab("trace")} />}
        </aside>}
      </div>
    </div>
  );
}

// Compact evidence summary from the real trace (staff only - requesters may not read the trace).
function AgentActivity({ caseId, token, rev, openTrace }) {
  const [steps, setSteps] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    api(`/api/cases/${caseId}/trace`, { token }).then(setSteps).catch((e) => setError(e.message));
  }, [caseId, token, rev]);
  const right = <button className="link" onClick={openTrace}>Full trace <ArrowRight /></button>;
  if (error) return <Card title="Agent activity"><p className="small">Trace unavailable: {error}</p></Card>;
  if (!steps) return <Card title="Agent activity" bodyClass="tight"><Loading rows={3} /></Card>;
  const llm = steps.filter((s) => s.kind === "llm").length;
  const evidence = steps.filter((s) => s.evidence_ref);
  const failed = steps.filter((s) => !s.ok).length;
  return (
    <Card title="Agent activity" right={right} bodyClass="tight">
      <div className="stat-row">
        <div className="stat"><div className="k">Model calls</div><div className="v">{llm}</div></div>
        <div className="stat"><div className="k">Tool calls</div><div className="v">{steps.length - llm}</div></div>
        <div className="stat"><div className="k">Evidence</div><div className="v">{evidence.length}</div></div>
      </div>
      {evidence.length === 0 ? <Empty compact title="No evidence collected yet">{failed ? `${failed} step(s) failed — see the trace.` : "The agent cites tool results as E# references."}</Empty> : (
        <div className="evidence-list">
          {evidence.slice(-5).reverse().map((s) => (
            <div key={s.id} className="ev">
              <Badge tone="success" className="mono" style={{ height: 20 }}>{s.evidence_ref}</Badge>
              <div style={{ minWidth: 0 }}><div className="tool">{s.tool_name}</div><div className="ex">{s.result_excerpt || s.reason}</div></div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function agentNotice(agent) {
  if (agent.status === "completed") return { tone: "success", text: "Agent replied." };
  if (agent.status === "escalated") return { tone: "warning", text: `Escalated to an engineer: ${agent.error}` };
  if (agent.status === "busy") return { tone: "warning", text: agent.error };
  if (agent.status === "failed") return { tone: "error", text: `Agent could not run (${agent.error}). Your input is saved; use Retry agent.` };
  return { tone: "info", text: `Agent: ${agent.status}` };
}

function Validation({ caseRow, token, run, busy }) {
  const [explanation, setExplanation] = useState("");
  const act = (action) => run(() => api(`/api/cases/${caseRow.id}/validation`,
    { method: "POST", token, body: { action, explanation } }));
  if (caseRow.status === "awaiting_validation") {
    return (
      <section className="card" data-testid="validation-panel">
        <header className="card-head"><CheckCircle2 size={16} style={{ color: "var(--accent)" }} /><h2>Did this solve your problem?</h2>
          <span className="hint">Only you can confirm the outcome of your case.</span></header>
        <div className="card-body stack-sm">
          <textarea className="textarea" data-testid="validation-explanation" rows={2} placeholder="If not, what is still wrong? (at least 10 characters)"
                    value={explanation} onChange={(e) => setExplanation(e.target.value)} />
          <div className="row">
            <Button variant="primary" icon={CheckCircle2} data-testid="confirm-resolved" disabled={busy} onClick={() => act("confirm_resolved")}>Yes, resolved</Button>
            <Button variant="danger" icon={XCircle} data-testid="report-unresolved" disabled={busy || explanation.trim().length < 10}
                    onClick={() => act("report_unresolved")}>Still not solved</Button>
          </div>
        </div>
      </section>
    );
  }
  if (caseRow.status === "closed") {
    return (
      <section className="card" data-testid="reopen-panel">
        <header className="card-head"><RotateCcw size={15} className="muted" /><h2>Problem came back?</h2>
          <span className="hint">Reopening sends the case back to the agent with your explanation.</span></header>
        <div className="card-body stack-sm">
          <textarea className="textarea" data-testid="reopen-explanation" rows={2} placeholder="Explain what is happening now (at least 10 characters)"
                    value={explanation} onChange={(e) => setExplanation(e.target.value)} />
          <div className="row">
            <Button icon={RotateCcw} data-testid="reopen" disabled={busy || explanation.trim().length < 10} onClick={() => act("reopen")}>Reopen case</Button>
          </div>
        </div>
      </section>
    );
  }
  return null;
}
