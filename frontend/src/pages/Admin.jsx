import { useState } from "react";
import { api } from "../api.js";

export default function Admin({ token }) {
  const [hours, setHours] = useState(0);
  const [report, setReport] = useState(null);
  const [armed, setArmed] = useState(false);
  const [message, setMessage] = useState(null);
  const [error, setError] = useState(null);

  const followups = async () => {
    setError(null);
    const body = hours > 0 ? { now: new Date(Date.now() + hours * 3600e3).toISOString().slice(0, 19).replace("T", " ") } : {};
    try { setReport(await api("/api/admin/run-followups", { method: "POST", token, body })); }
    catch (e) { setError(e.message); }
  };
  const reset = async () => {
    if (!armed) { setArmed(true); return; }
    setArmed(false); setError(null);
    try { await api("/api/admin/reset-demo", { method: "POST", token }); setMessage("Demo data reset to the seed state."); }
    catch (e) { setError(e.message); }
  };

  return (
    <section>
      <h2>Follow-ups</h2>
      <p className="small">Rule-based reminders (no AI): pending approvals, blocked or overdue tickets, cases waiting for
        the requester, finished deliveries. Optionally simulate time passing for the demo.</p>
      <label>Simulate hours later: <input type="number" min="0" value={hours} data-testid="followup-hours"
                                          onChange={(e) => setHours(Number(e.target.value))} /></label>{" "}
      <button data-testid="run-followups" onClick={followups}>Run follow-ups</button>
      {report && (
        <div className="panel" data-testid="followup-report">
          <p>Checked at {report.checked_at} UTC · {report.actions.length} action(s) · {report.skipped_recently_reminded} skipped (recently reminded)</p>
          <ul>{report.actions.map((a, i) => <li key={i}>{a.rule} · case #{a.case_id} · notified users {a.notified.join(", ")}</li>)}</ul>
        </div>
      )}
      <h2>Demo data</h2>
      <button data-testid="reset-demo" className={armed ? "danger" : ""} onClick={reset}>
        {armed ? "Click again to confirm reset" : "Reset demo data"}</button>
      {message && <p className="notice">{message}</p>}
      {error && <p className="error">{error}</p>}
    </section>
  );
}
