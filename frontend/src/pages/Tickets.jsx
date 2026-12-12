import { useEffect, useState } from "react";
import { Link2, Ticket as TicketIcon } from "lucide-react";
import { api, can, when } from "../api.js";
import { Badge, Empty, Loading, Notice, PageHeader, ago } from "../components/ui.jsx";

const STATUSES = ["open", "in_progress", "blocked", "done", "reopened"];
const TONE = { open: "neutral", in_progress: "info", blocked: "danger", done: "success", reopened: "warning" };
const label = (s) => s.replaceAll("_", " ");
const parse = (json) => { try { return JSON.parse(json) || []; } catch { return []; } };

export default function Tickets({ user, users = [], token, caseId, go }) {
  const [tickets, setTickets] = useState(null);
  const [error, setError] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [filter, setFilter] = useState("all");
  const load = () => api(`/api/tickets${caseId ? `?case_id=${caseId}` : ""}`, { token })
    .then(setTickets).catch((e) => setLoadError(e.message));
  useEffect(() => { load(); }, [token, caseId]);

  const update = async (t, status) => {
    setError(null);
    try { await api(`/api/tickets/${t.id}`, { method: "PATCH", token, body: { status } }); load(); }
    catch (e) { setError(`Ticket ${t.id}: ${e.message}`); }
  };
  const editable = can.updateTickets(user);
  const nameOf = (id) => users.find((u) => u.id === id)?.name;
  const shown = (tickets || []).filter((t) => filter === "all" || t.status === filter);

  const body = loadError ? <div className="card-body"><Notice tone="error">Could not load tickets: {loadError}</Notice></div>
    : !tickets ? <Loading rows={4} label="Loading tickets" />
    : tickets.length === 0 ? (
      <Empty icon={TicketIcon} title="No tickets.">
        {caseId ? "Tickets are created by the agent after the PRD for this case is approved." : "Engineering tickets appear here once a PRD is approved."}
      </Empty>)
    : shown.length === 0 ? <Empty compact title={`No ${label(filter)} tickets`} />
    : (
      <div className="table-wrap">
        <table className="table" data-testid="tickets">
          <thead><tr><th>ID</th><th>Ticket</th>{!caseId && <th>Case</th>}<th>Implements</th><th>Blocked by</th><th>Status</th><th>Updated</th></tr></thead>
          <tbody>{shown.map((t) => {
            const reqs = parse(t.requirement_refs), acs = parse(t.acceptance_criteria);
            return (
              <tr key={t.id} data-testid={`ticket-${t.id}`}>
                <td className="id">#{t.id}</td>
                <td className="wrap-cell" style={{ minWidth: 260 }}>
                  <div style={{ fontWeight: 500 }}>{t.title}</div>
                  <div className="small clamp-2" style={{ marginTop: 2 }} title={t.description}>{t.description}</div>
                  <div className="li-sub">{t.prd_version ? `PRD v${t.prd_version}` : ""}{t.assignee_id && nameOf(t.assignee_id) ? ` · ${nameOf(t.assignee_id)}` : ""}</div>
                </td>
                {!caseId && <td className="nowrap">{go ? <button className="link" onClick={() => go({ page: "case", caseId: t.case_id })}>#{t.case_id}</button> : `#${t.case_id}`}</td>}
                <td><span className="chips">{[...reqs, ...acs].map((r) => <span key={r} className="chip">{r}</span>)}{!reqs.length && !acs.length && <span className="muted">—</span>}</span></td>
                <td>{t.blocked_by_id ? <span className="row" style={{ gap: 4 }}><Link2 size={13} className="muted" />#{t.blocked_by_id}</span> : <span className="muted">—</span>}</td>
                <td>{editable ? (
                  <select className="select sm status-select" data-testid={`ticket-status-${t.id}`} value={t.status}
                          aria-label={`Status of ticket ${t.id}`} onChange={(e) => update(t, e.target.value)}>
                    {STATUSES.map((s) => <option key={s} value={s}>{label(s)}</option>)}
                  </select>) : <Badge tone={TONE[t.status]} dot>{label(t.status)}</Badge>}</td>
                <td className="nowrap muted" title={when(t.updated_at)}>{ago(t.updated_at)}</td>
              </tr>
            );
          })}</tbody>
        </table>
      </div>
    );

  const counts = Object.fromEntries(STATUSES.map((s) => [s, (tickets || []).filter((t) => t.status === s).length]));
  return (
    <div>
      {!caseId && <PageHeader title="Engineering tickets" sub="Work items the agent created from approved PRDs. Each one traces back to requirements and acceptance criteria." />}
      {error && <div style={{ marginBottom: 12 }}><Notice tone="error" data-testid="ticket-error" onClose={() => setError(null)}>{error}</Notice></div>}
      <section className="card">
        {tickets && tickets.length > 0 && (
          <div className="toolbar">
            <div className="seg cap" role="group" aria-label="Ticket status">
              <button className={filter === "all" ? "active" : ""} onClick={() => setFilter("all")}>All<span className="c">{tickets.length}</span></button>
              {STATUSES.filter((s) => counts[s]).map((s) => (
                <button key={s} className={filter === s ? "active" : ""} onClick={() => setFilter(s)}>{label(s)}<span className="c">{counts[s]}</span></button>))}
            </div>
            {!editable && <span className="count">Read-only for your role</span>}
          </div>
        )}
        {body}
      </section>
    </div>
  );
}
