import { useEffect, useState } from "react";
import { api, can, when } from "../api.js";

export default function Cases({ user, users, token, go }) {
  const [cases, setCases] = useState(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const nameOf = (id) => users.find((u) => u.id === id)?.name || `user ${id}`;

  const load = () => api("/api/cases", { token }).then(setCases).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [token]);

  const create = async (e) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      const res = await api("/api/cases", { method: "POST", token, body: { message: text } });
      setText("");
      go({ page: "case", caseId: res.case.id, agent: res.agent });   // show the agent's outcome on the case page
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };

  return (
    <section>
      <h2>Cases</h2>
      {can.createCase(user) && (
        <form className="new-case" onSubmit={create}>
          <textarea data-testid="new-case-text" placeholder="Describe the problem or request in your own words…"
                    value={text} onChange={(e) => setText(e.target.value)} rows={3} />
          <button data-testid="new-case-submit" disabled={busy || text.trim().length < 3}>
            {busy ? "Saving and asking the agent…" : "Raise case"}
          </button>
        </form>
      )}
      {error && <p className="error">{error}</p>}
      {!cases ? <p>Loading…</p> : cases.length === 0 ? <p className="muted">No cases yet.</p> : (
        <table className="grid" data-testid="case-table">
          <thead><tr><th>#</th><th>Title</th><th>Status</th><th>Category</th><th>Raised by</th><th>Agent</th><th>Updated</th></tr></thead>
          <tbody>
            {cases.map((c) => (
              <tr key={c.id} className="clickable" data-testid={`case-row-${c.id}`}
                  onClick={() => go({ page: "case", caseId: c.id })}>
                <td>{c.id}</td><td>{c.title}</td>
                <td><span className={`pill ${c.status}`}>{c.status.replaceAll("_", " ")}</span></td>
                <td>{c.category || "—"}</td><td>{nameOf(c.requester_id)}</td>
                <td className={c.agent_status === "failed" ? "error" : ""}>{c.agent_status}</td>
                <td>{when(c.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
