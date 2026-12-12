import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle, Bell, ChevronDown, ChevronRight, ClipboardCheck, FolderKanban, LayoutDashboard,
  Settings2, Ticket, Info,
} from "lucide-react";
import { api, can } from "./api.js";
import { Avatar, Notice, ROLE_LABEL, Spinner } from "./components/ui.jsx";
import Overview from "./pages/Overview.jsx";
import Cases from "./pages/Cases.jsx";
import CaseDetail from "./pages/CaseDetail.jsx";
import Inbox from "./pages/Inbox.jsx";
import Tickets from "./pages/Tickets.jsx";
import Admin from "./pages/Admin.jsx";

function loadSavedUser() {
  try { return localStorage.getItem("cr_user") || ""; } catch { return ""; }
}

const TITLES = { overview: "Overview", cases: "Cases", inbox: "Approvals", tickets: "Engineering tickets", admin: "Admin" };

export default function App() {
  const [users, setUsers] = useState([]);
  const [username, setUsername] = useState(loadSavedUser());
  const [health, setHealth] = useState(null);
  const [view, setView] = useState({ page: "overview" });   // {page, caseId?, tab?, filter?}
  const [error, setError] = useState(null);
  const [counts, setCounts] = useState({ approvals: null, unread: null });

  useEffect(() => {
    api("/api/demo/users").then(setUsers).catch((e) => setError(e.message));
    api("/api/health").then(setHealth).catch(() => {});
  }, []);

  const user = users.find((u) => u.username === username);
  const token = user?.api_token;
  const staff = user && can.seeStaffViews(user);

  // Sidebar counters: real pending approvals for this role and unread notifications. Refreshed on navigation.
  const refreshCounts = useCallback(() => {
    if (!token) return;
    if (staff) api("/api/approvals", { token }).then((a) => setCounts((c) => ({ ...c, approvals: a.length }))).catch(() => {});
    api("/api/notifications", { token })
      .then((n) => setCounts((c) => ({ ...c, unread: n.filter((x) => !x.is_read).length }))).catch(() => {});
  }, [token, staff]);
  useEffect(() => { refreshCounts(); }, [refreshCounts, view]);

  const choose = (name) => {
    setUsername(name);
    setCounts({ approvals: null, unread: null });
    setView({ page: "overview" });
    try { localStorage.setItem("cr_user", name); } catch { /* storage unavailable: fine */ }
  };

  if (error) {
    return (
      <div className="login-wrap"><div className="login">
        <Notice tone="error"><b>Backend unreachable.</b> {error}. Start the server with <code>./run.sh</code> and reload.</Notice>
      </div></div>
    );
  }
  if (!users.length) return <div className="login-wrap"><Spinner size={18} /></div>;
  if (!user) return <Login users={users} onChoose={choose} />;

  const nav = [{ key: "overview", label: "Overview", icon: LayoutDashboard },
               { key: "cases", label: "Cases", icon: FolderKanban }];
  if (staff) {
    nav.push({ key: "inbox", label: "Approvals", icon: ClipboardCheck, count: counts.approvals },
             { key: "tickets", label: "Tickets", icon: Ticket });
  } else {
    nav.push({ key: "inbox", label: "Notifications", icon: Bell, count: counts.unread });
  }
  const admin = can.admin(user) ? [{ key: "admin", label: "Admin", icon: Settings2 }] : [];
  const ctx = { user, users, token, go: setView, refreshCounts };
  const section = view.page === "case" ? "cases" : view.page;

  return (
    <div className="shell">
      <aside className="sidebar" aria-label="Main navigation">
        <div className="brand">
          <div className="brand-mark">CR</div>
          <div><div className="brand-name">CredResolve</div><div className="brand-sub">Product & engineering agent</div></div>
        </div>
        <nav className="nav">
          <div className="nav-label">Workspace</div>
          {nav.map((item) => <NavItem key={item.key} item={item} active={section === item.key} onClick={() => setView({ page: item.key })} />)}
          {admin.length > 0 && <div className="nav-label">System</div>}
          {admin.map((item) => <NavItem key={item.key} item={item} active={section === item.key} onClick={() => setView({ page: item.key })} />)}
        </nav>
        <div className="sidebar-foot">
          <div className="me" data-testid="current-user">
            <Avatar name={user.name} seed={user.id} />
            <div><div className="me-name">{user.name}</div><div className="me-role">{ROLE_LABEL[user.role] || user.role}</div></div>
          </div>
          <label className="switch">
            <span className="switch-label">Demo: view as</span>
            <select value={username} onChange={(e) => choose(e.target.value)} data-testid="user-switch">
              {users.map((u) => <option key={u.username} value={u.username}>{u.name} · {u.role}</option>)}
            </select>
            <ChevronDown style={{ top: 29 }} />
          </label>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="crumbs">
            {view.page === "case" ? (<>
              <button onClick={() => setView({ page: "cases" })}>Cases</button><ChevronRight />
              <span className="here">Case #{view.caseId}</span>
            </>) : <span className="here">{TITLES[view.page]}</span>}
          </div>
          <div className="topbar-right">
            {health && (
              <span className="sys" title={health.llm_configured ? `Agent model: ${health.llm_model}` : "No LLM key configured"}>
                <span className={`dot ${health.llm_configured ? "ok" : "warn"}`} />
                {health.llm_configured ? <>Agent online · <span className="mono">{health.llm_model}</span></> : "Agent offline"}
              </span>
            )}
          </div>
        </header>
        {health && !health.llm_configured && (
          <div className="sys-banner"><AlertTriangle />
            <div><b>LLM not configured:</b> cases are saved, and agent turns show "failed" until a key is set
              (then use Retry). Demo cases marked [Replay demo] were produced with scripted model decisions.</div>
          </div>
        )}
        <main className="content" key={user.username}>{/* remount pages on user switch: no state leaks between users */}
          {view.page === "overview" && <Overview {...ctx} />}
          {view.page === "cases" && <Cases {...ctx} initialFilter={view.filter} />}
          {view.page === "case" && <CaseDetail {...ctx} key={view.caseId} caseId={view.caseId} initialTab={view.tab} initialAgent={view.agent} />}
          {view.page === "inbox" && <Inbox {...ctx} />}
          {view.page === "tickets" && <Tickets {...ctx} />}
          {view.page === "admin" && <Admin {...ctx} health={health} />}
        </main>
      </div>
    </div>
  );
}

function NavItem({ item: { key, label, icon: Icon, count }, active, onClick }) {
  return (
    <button data-testid={`nav-${key}`} className={`nav-item ${active ? "active" : ""}`} onClick={onClick}
            aria-current={active ? "page" : undefined}>
      <Icon />{label}{count > 0 && <span className="nav-count">{count}</span>}
    </button>
  );
}

function Login({ users, onChoose }) {
  return (
    <div className="login-wrap">
      <div className="login">
        <div className="brand">
          <div className="brand-mark">CR</div>
          <div><div className="brand-name">CredResolve</div><div className="brand-sub">Product & engineering agent</div></div>
        </div>
        <section className="card">
          <header className="card-head"><h2>Choose a workspace user</h2></header>
          <div className="login-list">
            {users.map((u) => (
              <button key={u.username} className="login-user" data-testid={`login-${u.username}`} onClick={() => onChoose(u.username)}>
                <Avatar name={u.name} seed={u.id} />
                <div><div className="n">{u.name}</div><div className="r">{ROLE_DESC[u.role] || u.role}</div></div>
                <ChevronRight />
              </button>
            ))}
          </div>
        </section>
        <p className="login-note"><Info />Seeded demo accounts. A production deployment would use proper sign-in;
          every permission is enforced by the backend, not by this screen.</p>
      </div>
    </div>
  );
}

const ROLE_DESC = {
  requester: "Requester · raises and validates cases",
  pm: "Product manager · approves PRDs and decisions",
  engineer: "Engineer · reviews PRs and works tickets",
  admin: "Admin · all approvals, follow-ups, demo data",
};
