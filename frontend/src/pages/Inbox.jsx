import { useEffect, useState } from "react";
import { ArrowUpRight, Bell, CheckCheck, CheckCircle2, ClipboardCheck, ShieldCheck } from "lucide-react";
import { api, can, when } from "../api.js";
import { Badge, Button, Card, Empty, Loading, Notice, PageHeader, ROLE_LABEL, ago } from "../components/ui.jsx";
import { ConflictCard } from "./Prd.jsx";
import { APPROVAL_META } from "./Overview.jsx";

// [decision, label, button style]. The backend decides who may choose what; the UI only offers the options.
const CHOICES = {
  prd: [["approve", "Approve PRD", "primary"], ["reject", "Reject", "danger"]],
  reclassification: [["approve", "Confirm intended behaviour", "primary"], ["reject", "Reject: it is a bug", "danger"]],
  conflict: [["keep_existing", "Keep original", ""], ["accept_new", "Accept change", "primary"]],
  pr: [["approve", "Approve & merge", "primary"], ["reject", "Reject PR", "danger"]],
};
const EXPLAIN = {
  prd: (a) => `Approve version v${a.target_version} of the requirements. Approval is bound to this exact version — any later edit needs a new approval.`,
  reclassification: () => "The agent believes the reported behaviour is intended (a business or compliance rule), not a bug. Confirm it, or reject to send the case back for investigation.",
  conflict: () => "A stakeholder wants to change an agreed requirement. The original stays in force until a PM other than the change's author decides.",
  pr: () => "The agent's fix passed the sandbox test suite. Approving merges the branch into main; rejecting deletes the branch. The fix attempt and its test output are in the case's agent trace.",
};
const COMMENT_REQUIRED = { reject: true, keep_existing: true };

export default function Inbox({ user, token, go, refreshCounts }) {
  const [approvals, setApprovals] = useState(null);
  const [notes, setNotes] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [type, setType] = useState("all");
  const staff = can.seeStaffViews(user);

  const load = () => {
    if (staff) api("/api/approvals", { token }).then(setApprovals).catch((e) => setLoadError(e.message));
    api("/api/notifications", { token }).then(setNotes).catch(() => setNotes([]));
    refreshCounts?.();
  };
  useEffect(() => { load(); }, [token]);

  const decide = async (a, decision, comment) => {
    setError(null); setResult(null);
    try {
      const r = await api(`/api/approvals/${a.id}/decide`, { method: "POST", token, body: { decision, comment } });
      setResult(`Approval #${a.id}: ${decision.replace("_", " ")} recorded. Agent: ${r.agent?.status}` +
                (r.agent?.error ? ` (${r.agent.error})` : ""));
      load();
    } catch (e) { setError(`Approval #${a.id}: ${e.message}`); }
  };
  const markRead = (id) => api(`/api/notifications/${id}/read`, { method: "POST", token }).then(load);
  const markAll = async () => {
    for (const n of (notes || []).filter((x) => !x.is_read)) await api(`/api/notifications/${n.id}/read`, { method: "POST", token });
    load();
  };

  const types = approvals ? ["all", ...Object.keys(APPROVAL_META).filter((k) => approvals.some((a) => a.approval_type === k))] : [];
  const shown = (approvals || []).filter((a) => type === "all" || a.approval_type === type);
  const unread = (notes || []).filter((n) => !n.is_read).length;

  const notifications = (
    <Card title="Notifications" hint={unread ? `${unread} unread` : undefined} bodyClass="tight"
          right={unread > 0 && <button className="link" data-testid="mark-all-read" onClick={markAll}><CheckCheck />Mark all read</button>}>
      {notes === null ? <Loading rows={3} /> : (
        <ul className="list" data-testid="notifications" style={{ margin: 0, padding: 0, listStyle: "none" }}>
          {notes.length === 0 && <li><Empty compact icon={Bell} title="No notifications">Updates about your cases and decisions show up here.</Empty></li>}
          {notes.map((n) => (
            <li key={n.id} className={`list-item ${n.is_read ? "read" : ""}`}>
              {n.is_read ? <span className="read-spacer" /> : <span className="unread-dot" title="Unread" />}
              <div className="li-main">
                <div style={{ fontSize: 13, color: n.is_read ? "var(--text-2)" : "var(--text)", lineHeight: 1.5 }}>{n.body}</div>
                <div className="row" style={{ marginTop: 4, gap: 12 }}>
                  <span className="li-sub" style={{ marginTop: 0 }} title={when(n.created_at)}>{ago(n.created_at)}</span>
                  {n.case_id && <button className="link" style={{ fontSize: 12 }} onClick={() => go({ page: "case", caseId: n.case_id })}>Open case #{n.case_id}</button>}
                  {!n.is_read && <button className="link" style={{ fontSize: 12, color: "var(--text-2)" }} onClick={() => markRead(n.id)}>Mark read</button>}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );

  if (!staff) {
    return (<div><PageHeader title="Notifications" sub="Updates about the cases you have raised." />{notifications}</div>);
  }

  return (
    <div>
      <PageHeader title="Approvals" sub={`Decisions that need a ${ROLE_LABEL[user.role]?.toLowerCase() || user.role}. The agent can propose, but only people decide.`} />
      <div className="grid-dash">
        <div className="stack">
          {result && <Notice tone="success" data-testid="decision-result" onClose={() => setResult(null)}>{result}</Notice>}
          {error && <Notice tone="error" data-testid="decision-error" onClose={() => setError(null)}>{error}</Notice>}
          {approvals && approvals.length > 0 && types.length > 2 && (
            <div className="seg" role="group" aria-label="Approval type" style={{ alignSelf: "flex-start" }}>
              {types.map((k) => (
                <button key={k} className={type === k ? "active" : ""} onClick={() => setType(k)}>
                  {k === "all" ? "All" : APPROVAL_META[k].label}
                  <span className="c">{k === "all" ? approvals.length : approvals.filter((a) => a.approval_type === k).length}</span>
                </button>))}
            </div>
          )}
          {loadError ? <Notice tone="error">Could not load approvals: {loadError}</Notice>
            : !approvals ? <div className="card"><Loading rows={5} label="Loading approvals" /></div>
            : approvals.length === 0 ? (
              <div className="card"><Empty icon={CheckCircle2} title="Nothing waiting for you." data-testid="no-approvals">
                New PRDs, pull requests, reclassifications and requirement conflicts for your role will appear here.</Empty></div>)
            : shown.map((a) => <ApprovalCard key={a.id} a={a} user={user} onDecide={decide} go={go} />)}
        </div>
        <div className="stack">
          <Card title="How decisions work">
            <ul className="stack-sm small" style={{ margin: 0, paddingLeft: 0, listStyle: "none" }}>
              <li className="row" style={{ alignItems: "flex-start" }}><ShieldCheck size={14} style={{ marginTop: 2, flex: "none" }} />Every decision is checked by the backend against your role.</li>
              <li className="row" style={{ alignItems: "flex-start" }}><ClipboardCheck size={14} style={{ marginTop: 2, flex: "none" }} />Rejecting, or keeping an original requirement, needs a comment.</li>
            </ul>
          </Card>
          {notifications}
        </div>
      </div>
    </div>
  );
}

function ApprovalCard({ a, user, onDecide, go }) {
  const [comment, setComment] = useState("");
  const [pending, setPending] = useState(null);
  const meta = APPROVAL_META[a.approval_type] || { label: a.approval_type, icon: ClipboardCheck };
  const Icon = meta.icon;
  const click = async (d) => { setPending(d); await onDecide(a, d, comment); setPending(null); };
  return (
    <section className="card approval" data-testid={`approval-${a.id}`} data-approval-type={a.approval_type}>
      <div className="approval-head">
        <span className="approval-icon"><Icon /></span>
        <div style={{ minWidth: 0, flex: 1 }}>
          <div className="approval-title">{a.case_title}</div>
          <div className="approval-sub">
            <Badge tone="warning">{meta.label}{a.target_version ? ` · v${a.target_version}` : ""}</Badge>
            <span className="num">#{a.id}</span><span className="sep" />case #{a.case_id}<span className="sep" />
            needs {ROLE_LABEL[a.approver_role]?.toLowerCase() || a.approver_role}<span className="sep" />
            <span title={when(a.created_at)}>requested {ago(a.created_at)}</span>
          </div>
        </div>
        <button className="btn ghost sm" onClick={() => go({ page: "case", caseId: a.case_id, tab: a.approval_type === "prd" ? "prd" : a.approval_type === "pr" ? "trace" : "conversation" })}>
          Open case<ArrowUpRight /></button>
      </div>
      <p className="approval-explain">{EXPLAIN[a.approval_type]?.(a)}</p>
      {a.conflict && <div className="approval-body stack-sm"><ConflictCard c={a.conflict} />
        {a.conflict.proposed?.requested_by === user.name &&
          <Notice tone="warning">You proposed this change, so another product manager has to decide it.</Notice>}</div>}
      <div className="approval-actions">
        <textarea className="textarea" rows={1} data-testid={`comment-${a.id}`} aria-label="Decision comment"
                  placeholder="Comment — required to reject or keep the original" value={comment} onChange={(e) => setComment(e.target.value)} />
        <div className="btns">
          {(CHOICES[a.approval_type] || []).map(([d, label, variant]) => (
            <Button key={d} variant={variant} data-testid={`decide-${a.id}-${d}`} busy={pending === d} disabled={pending !== null}
                    title={COMMENT_REQUIRED[d] ? "Needs a comment" : undefined} onClick={() => click(d)}>{label}</Button>
          ))}
        </div>
      </div>
    </section>
  );
}
