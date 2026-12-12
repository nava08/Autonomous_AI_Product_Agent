import { useEffect, useState } from "react";
import { api, can, when } from "../api.js";
import { ConflictCard } from "./Prd.jsx";

const CHOICES = {
  prd: [["approve", "Approve PRD"], ["reject", "Reject"]],
  reclassification: [["approve", "Confirm intended behaviour"], ["reject", "Reject: it is a bug"]],
  conflict: [["keep_existing", "Keep original"], ["accept_new", "Accept change"]],
  pr: [["approve", "Approve & merge"], ["reject", "Reject PR"]],
};

export default function Inbox({ user, token, go }) {
  const [approvals, setApprovals] = useState(null);
  const [notes, setNotes] = useState([]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const staff = can.seeStaffViews(user);

  const load = () => {
    if (staff) api("/api/approvals", { token }).then(setApprovals).catch((e) => setError(e.message));
    api("/api/notifications", { token }).then(setNotes).catch(() => {});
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

  return (
    <section>
      {staff && (<>
        <h2>Pending approvals</h2>
        {result && <p className="notice" data-testid="decision-result">{result}</p>}
        {error && <p className="error" data-testid="decision-error">{error}</p>}
        {!approvals ? <p>Loading…</p> : approvals.length === 0 ? <p className="muted" data-testid="no-approvals">Nothing waiting for you.</p> :
          approvals.map((a) => <ApprovalCard key={a.id} a={a} onDecide={decide} go={go} />)}
      </>)}
      <h2>Notifications</h2>
      <ul className="notes" data-testid="notifications">
        {notes.length === 0 && <li className="muted">No notifications.</li>}
        {notes.map((n) => (
          <li key={n.id} className={n.is_read ? "read" : ""}>
            <span>{n.body}</span> <span className="small">{when(n.created_at)}</span>
            {n.case_id && <button className="link" onClick={() => go({ page: "case", caseId: n.case_id })}>open case</button>}
            {!n.is_read && <button className="link" onClick={() => markRead(n.id)}>mark read</button>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function ApprovalCard({ a, onDecide, go }) {
  const [comment, setComment] = useState("");
  return (
    <div className="panel" data-testid={`approval-${a.id}`}>
      <h3>#{a.id} · {a.approval_type}{a.target_version ? ` v${a.target_version}` : ""} · case #{a.case_id}: {a.case_title}</h3>
      <p className="small">Needs: {a.approver_role} · requested {when(a.created_at)}{" "}
        <button className="link" onClick={() => go({ page: "case", caseId: a.case_id, tab: a.approval_type === "prd" ? "prd" : "conversation" })}>
          open case</button></p>
      {a.conflict && <ConflictCard c={a.conflict} />}
      <textarea rows={2} data-testid={`comment-${a.id}`} placeholder="Comment (required to reject / keep original)"
                value={comment} onChange={(e) => setComment(e.target.value)} />
      <div className="actions">
        {CHOICES[a.approval_type].map(([d, label]) => (
          <button key={d} data-testid={`decide-${a.id}-${d}`} onClick={() => onDecide(a, d, comment)}>{label}</button>
        ))}
      </div>
    </div>
  );
}
