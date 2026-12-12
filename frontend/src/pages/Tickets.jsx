import { useEffect, useState } from "react";
import { api, can, when } from "../api.js";

const STATUSES = ["open", "in_progress", "blocked", "done", "reopened"];

export default function Tickets({ user, token, caseId, go }) {
  const [tickets, setTickets] = useState(null);
  const [error, setError] = useState(null);
  const load = () => api(`/api/tickets${caseId ? `?case_id=${caseId}` : ""}`, { token })
    .then(setTickets).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [token, caseId]);

  const update = async (t, status) => {
    setError(null);
    try { await api(`/api/tickets/${t.id}`, { method: "PATCH", token, body: { status } }); load(); }
    catch (e) { setError(`Ticket ${t.id}: ${e.message}`); }
  };

  return (
    <section>
      {!caseId && <h2>Engineering tickets</h2>}
      {error && <p className="error" data-testid="ticket-error">{error}</p>}
      {!tickets ? <p>Loading…</p> : tickets.length === 0 ? <p className="muted">No tickets.</p> : (
        <table className="grid" data-testid="tickets">
          <thead><tr><th>#</th><th>Case</th><th>Title</th><th>Requirements</th><th>Blocked by</th><th>Status</th><th>Updated</th></tr></thead>
          <tbody>{tickets.map((t) => (
            <tr key={t.id} data-testid={`ticket-${t.id}`}>
              <td>{t.id}</td>
              <td>{go ? <button className="link" onClick={() => go({ page: "case", caseId: t.case_id })}>#{t.case_id}</button> : `#${t.case_id}`}</td>
              <td title={t.description}>{t.title}</td>
              <td>{t.requirement_refs ? JSON.parse(t.requirement_refs).join(", ") : "—"}</td>
              <td>{t.blocked_by_id ? `#${t.blocked_by_id}` : "—"}</td>
              <td>{can.updateTickets(user) ? (
                <select data-testid={`ticket-status-${t.id}`} value={t.status} onChange={(e) => update(t, e.target.value)}>
                  {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>) : t.status}</td>
              <td>{when(t.updated_at)}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </section>
  );
}
