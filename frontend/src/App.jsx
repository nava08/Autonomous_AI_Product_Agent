import { useEffect, useState } from "react";
import { api, can } from "./api.js";
import Cases from "./pages/Cases.jsx";
import CaseDetail from "./pages/CaseDetail.jsx";
import Inbox from "./pages/Inbox.jsx";
import Tickets from "./pages/Tickets.jsx";
import Admin from "./pages/Admin.jsx";

function loadSavedUser() {
  try { return localStorage.getItem("cr_user") || ""; } catch { return ""; }
}

export default function App() {
  const [users, setUsers] = useState([]);
  const [username, setUsername] = useState(loadSavedUser());
  const [health, setHealth] = useState(null);
  const [view, setView] = useState({ page: "cases" });   // {page, caseId?, tab?}
  const [error, setError] = useState(null);

  useEffect(() => {
    api("/api/demo/users").then(setUsers).catch((e) => setError(e.message));
    api("/api/health").then(setHealth).catch(() => {});
  }, []);

  const user = users.find((u) => u.username === username);
  const choose = (name) => {
    setUsername(name);
    setView({ page: "cases" });
    try { localStorage.setItem("cr_user", name); } catch { /* storage unavailable: fine */ }
  };

  if (error) return <main className="page"><p className="error">Backend unreachable: {error}</p></main>;
  if (!user) return <Login users={users} onChoose={choose} />;

  const tabs = [["cases", "Cases"]];
  if (can.seeStaffViews(user)) tabs.push(["inbox", "Approvals & inbox"], ["tickets", "Tickets"]);
  else tabs.push(["inbox", "Notifications"]);
  if (can.admin(user)) tabs.push(["admin", "Admin"]);
  const ctx = { user, users, token: user.api_token, go: setView };

  return (
    <div>
      <header className="topbar">
        <strong>CredResolve AI Agent</strong>
        <nav>
          {tabs.map(([key, label]) => (
            <button key={key} data-testid={`nav-${key}`} className={view.page === key ? "active" : ""}
                    onClick={() => setView({ page: key })}>{label}</button>
          ))}
        </nav>
        <span className="who" data-testid="current-user">
          {user.name} · {user.role}{" "}
          <select value={username} onChange={(e) => choose(e.target.value)} data-testid="user-switch">
            {users.map((u) => <option key={u.username} value={u.username}>{u.name}</option>)}
          </select>
        </span>
      </header>
      {health && !health.llm_configured && (
        <div className="banner">LLM not configured: cases are saved, and agent turns show "failed" until a key is set
          (then use Retry). Demo cases marked [Replay demo] were produced with scripted model decisions.</div>
      )}
      <main className="page">
        {view.page === "cases" && <Cases {...ctx} />}
        {view.page === "case" && <CaseDetail {...ctx} key={view.caseId} caseId={view.caseId} initialTab={view.tab} initialAgent={view.agent} />}
        {view.page === "inbox" && <Inbox {...ctx} />}
        {view.page === "tickets" && <Tickets {...ctx} />}
        {view.page === "admin" && <Admin {...ctx} />}
      </main>
    </div>
  );
}

function Login({ users, onChoose }) {
  return (
    <main className="page login">
      <h1>CredResolve AI Agent</h1>
      <p>Choose a demo user (seeded accounts; a real system would use proper sign-in).</p>
      <div className="user-grid">
        {users.map((u) => (
          <button key={u.username} data-testid={`login-${u.username}`} onClick={() => onChoose(u.username)}>
            <strong>{u.name}</strong><span>{u.role}</span>
          </button>
        ))}
      </div>
    </main>
  );
}
