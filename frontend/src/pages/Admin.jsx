import { useState } from "react";
import {
  AlarmClock, AlertTriangle, CheckCircle2, ClipboardCheck, Database, Hourglass, Play, RotateCcw, Ticket, UserCheck, Users,
} from "lucide-react";
import { api } from "../api.js";
import { Avatar, Badge, Button, Card, Empty, Notice, PageHeader, ROLE_LABEL } from "../components/ui.jsx";

// Descriptions of the backend's follow-up rules (app/followups.py); thresholds live in backend config.
const RULES = {
  pending_approval: { icon: ClipboardCheck, text: "Approval pending longer than 24 h → remind the approver role" },
  blocked_ticket: { icon: AlertTriangle, text: "Ticket blocked longer than 24 h → tell PMs and the assignee" },
  overdue_ticket: { icon: Ticket, text: "Open ticket untouched for 3 days → remind engineering" },
  awaiting_validation: { icon: UserCheck, text: "Case waiting on its requester for 48 h → remind the requester" },
  ready_for_validation: { icon: CheckCircle2, text: "All tickets of a delivery done → ask the requester to validate" },
};

export default function Admin({ token, users, go, health }) {
  const [hours, setHours] = useState(0);
  const [report, setReport] = useState(null);
  const [running, setRunning] = useState(false);
  const [armed, setArmed] = useState(false);
  const [message, setMessage] = useState(null);
  const [error, setError] = useState(null);

  const followups = async () => {
    setError(null); setRunning(true);
    const body = hours > 0 ? { now: new Date(Date.now() + hours * 3600e3).toISOString().slice(0, 19).replace("T", " ") } : {};
    try { setReport(await api("/api/admin/run-followups", { method: "POST", token, body })); }
    catch (e) { setError(e.message); } finally { setRunning(false); }
  };
  const reset = async () => {
    if (!armed) { setArmed(true); return; }
    setArmed(false); setError(null); setMessage(null);
    try { await api("/api/admin/reset-demo", { method: "POST", token }); setMessage("Demo data reset to the seed state."); setReport(null); }
    catch (e) { setError(e.message); }
  };

  return (
    <div>
      <PageHeader title="Admin" sub="Follow-up reminders, system status and demo data." />
      {error && <div style={{ marginBottom: 16 }}><Notice tone="error" onClose={() => setError(null)}>{error}</Notice></div>}
      <div className="grid-2">
        <div className="stack">
          <Card title="Follow-ups" hint="Rule-based reminders · no AI, no scheduler">
            <div className="stack">
              <p className="small">Running follow-ups checks every rule once and notifies the right people. The same item is not
                reminded again within 24 hours, so running it twice does not spam anyone. For the demo you can simulate time passing.</p>
              <ul className="rule-list">
                {Object.entries(RULES).map(([k, r]) => <li key={k}><r.icon />{r.text}</li>)}
              </ul>
              <div className="inline-form">
                <label className="field"><span>Simulate hours later</span>
                  <input className="input num" type="number" min="0" value={hours} data-testid="followup-hours"
                         onChange={(e) => setHours(Number(e.target.value))} /></label>
                <Button variant="primary" icon={Play} busy={running} data-testid="run-followups" onClick={followups} disabled={running}>Run follow-ups</Button>
                {hours > 0 && <span className="small"><Hourglass size={12} style={{ verticalAlign: -1 }} /> Checks as if it were {hours} h from now</span>}
              </div>
            </div>
          </Card>

          {report && (
            <section className="card" data-testid="followup-report">
              <header className="card-head"><AlarmClock size={15} className="muted" /><h2>Follow-up report</h2>
                <span className="hint">Checked at {report.checked_at} UTC · {report.actions.length} action(s) · {report.skipped_recently_reminded} skipped (recently reminded)</span></header>
              {report.actions.length === 0 ? <Empty compact icon={CheckCircle2} title="Nothing to follow up">Every rule was checked; no item crossed its threshold.</Empty> : (
                <div className="table-wrap"><table className="table">
                  <thead><tr><th>Rule</th><th>Case</th><th>Notified</th></tr></thead>
                  <tbody>{report.actions.map((a, i) => (
                    <tr key={i}>
                      <td><Badge className="mono">{a.rule}</Badge></td>
                      <td>{a.case_id ? <button className="link" onClick={() => go({ page: "case", caseId: a.case_id })}>#{a.case_id}</button> : "—"}</td>
                      <td className="wrap-cell">{a.notified.map((id) => users.find((u) => u.id === id)?.name || `user ${id}`).join(", ")}</td>
                    </tr>))}</tbody>
                </table></div>
              )}
            </section>
          )}

          <Card title="Demo data" className="danger-zone">
            <div className="row" style={{ alignItems: "flex-start", gap: 16 }}>
              <Database size={18} className="muted" style={{ marginTop: 2, flex: "none" }} />
              <div style={{ flex: 1 }}>
                <p style={{ fontWeight: 500 }}>Reset demo data</p>
                <p className="small">Re-creates the database from the seed state and resets the sandbox repository. All cases, PRDs,
                  approvals and tickets are removed. This cannot be undone.</p>
              </div>
              <div className="row">
                {armed && <Button variant="ghost" onClick={() => setArmed(false)}>Cancel</Button>}
                <Button variant="danger" className={armed ? "armed" : ""} icon={RotateCcw} data-testid="reset-demo" onClick={reset}>
                  {armed ? "Click again to confirm reset" : "Reset demo data"}</Button>
              </div>
            </div>
            {message && <div style={{ marginTop: 14 }}><Notice tone="success">{message}</Notice></div>}
          </Card>
        </div>

        <aside className="stack">
          <Card title="System">
            <dl className="dl">
              <dt>Agent model</dt>
              <dd>{health?.llm_configured ? <span className="mono">{health.llm_model}</span> : <Badge tone="warning" dot>not configured</Badge>}</dd>
              <dt>API</dt><dd>{health ? <Badge tone="success" dot>{health.status}</Badge> : "—"}</dd>
            </dl>
          </Card>
          <Card title="Users & roles" hint={`${users.length}`} bodyClass="tight">
            <div className="list">{users.map((u) => (
              <div key={u.id} className="list-item" style={{ alignItems: "center" }}>
                <Avatar size="sm" name={u.name} seed={u.id} />
                <div className="li-main"><div className="li-title">{u.name}</div></div>
                <Badge>{ROLE_LABEL[u.role] || u.role}</Badge>
              </div>))}</div>
            <div className="card-foot small"><Users size={12} style={{ verticalAlign: -1 }} /> Roles are enforced on every API request.</div>
          </Card>
        </aside>
      </div>
    </div>
  );
}
