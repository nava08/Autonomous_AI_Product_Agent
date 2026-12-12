import { useEffect, useMemo, useState } from "react";
import { AlertCircle, ArrowDownUp, FolderOpen, Loader2, Plus, Search, SearchX, Send } from "lucide-react";
import { api, can, when } from "../api.js";
import {
  Avatar, Button, Empty, Loading, Notice, PageHeader, Priority, StatusBadge, STATUS, STATUS_ORDER, CATEGORIES,
  PRIORITY_RANK, PRIORITY_RULE, ago, priorityOf,
} from "../components/ui.jsx";

// Quick views; "attention" = derived high priority (escalated or agent failed).
const VIEWS = [["all", "All"], ["open", "Open"], ["attention", "Needs attention"], ["closed", "Closed"]];

export default function Cases({ user, users, token, go, initialFilter }) {
  const [cases, setCases] = useState(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [query, setQuery] = useState("");
  const [view, setView] = useState(VIEWS.some(([k]) => k === initialFilter) ? initialFilter : "all");
  const [status, setStatus] = useState(STATUS[initialFilter] && initialFilter !== "closed" ? initialFilter : "");
  const [category, setCategory] = useState("");
  const [sort, setSort] = useState("updated");
  const nameOf = (id) => users.find((u) => u.id === id)?.name || `user ${id}`;
  const staff = can.seeStaffViews(user);

  const load = () => api("/api/cases", { token }).then(setCases).catch((e) => setLoadError(e.message));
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

  const counts = useMemo(() => {
    const c = cases || [];
    return { all: c.length, open: c.filter((x) => x.status !== "closed").length,
             attention: c.filter((x) => priorityOf(x) === "high").length, closed: c.filter((x) => x.status === "closed").length };
  }, [cases]);

  const shown = useMemo(() => {
    if (!cases) return [];
    const q = query.trim().toLowerCase().replace(/^#/, "");
    const rows = cases.filter((c) =>
      (view === "all" || (view === "open" && c.status !== "closed") || (view === "closed" && c.status === "closed")
        || (view === "attention" && priorityOf(c) === "high"))
      && (!status || c.status === status)
      && (!category || (category === "none" ? !c.category : c.category === category))
      && (!q || c.title.toLowerCase().includes(q) || String(c.id) === q || nameOf(c.requester_id).toLowerCase().includes(q)));
    const by = {
      updated: (a, b) => b.updated_at.localeCompare(a.updated_at),
      priority: (a, b) => PRIORITY_RANK[priorityOf(a)] - PRIORITY_RANK[priorityOf(b)] || b.updated_at.localeCompare(a.updated_at),
      id: (a, b) => b.id - a.id,
    }[sort];
    return [...rows].sort(by);
  }, [cases, query, view, status, category, sort, users]);

  const filtered = query || status || category || view !== "all";
  const clear = () => { setQuery(""); setStatus(""); setCategory(""); setView("all"); };

  return (
    <div>
      <PageHeader title="Cases" sub={staff ? "Every request and incident handled by the agent." : "Requests you have raised."} />

      {can.createCase(user) && (
        <form className="card composer-card" onSubmit={create} style={{ marginBottom: 20 }}>
          <header className="card-head"><Plus size={15} className="muted" /><h2>Raise a new case</h2>
            <span className="hint">Describe it in your own words — the agent investigates and asks if it needs more.</span></header>
          <div className="card-body">
            <textarea className="textarea" data-testid="new-case-text" rows={3} value={text}
                      placeholder="e.g. Customers are not receiving WhatsApp payment reminders since this morning."
                      onChange={(e) => setText(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim().length >= 3) create(e); }} />
            {error && <Notice tone="error">{error}</Notice>}
            <div className="composer-foot">
              <span className="hint">{busy ? "Saving your case and running the agent — this can take a few seconds." : "Ctrl / ⌘ + Enter to submit"}</span>
              <span className="spacer" />
              <Button variant="primary" icon={Send} busy={busy} data-testid="new-case-submit" disabled={busy || text.trim().length < 3}>
                {busy ? "Saving and asking the agent…" : "Raise case"}
              </Button>
            </div>
          </div>
        </form>
      )}

      <section className="card">
        <div className="toolbar">
          <div className="seg" role="group" aria-label="Quick view">
            {VIEWS.map(([k, label]) => (
              <button key={k} type="button" className={view === k ? "active" : ""} data-testid={`view-${k}`} onClick={() => setView(k)}>
                {label}<span className="c">{counts[k]}</span>
              </button>
            ))}
          </div>
          <label className="search">
            <Search /><span className="sr-only">Search cases</span>
            <input className="input" data-testid="case-search" placeholder="Search title, #id or requester" value={query}
                   onChange={(e) => setQuery(e.target.value)} />
          </label>
          <select className="select sm" aria-label="Status" data-testid="filter-status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Any status</option>
            {STATUS_ORDER.map((s) => <option key={s} value={s}>{STATUS[s].label}</option>)}
          </select>
          <select className="select sm" aria-label="Category" data-testid="filter-category" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">Any category</option>
            {CATEGORIES.map((k) => <option key={k} value={k}>{k}</option>)}
            <option value="none">unclassified</option>
          </select>
          <select className="select sm" aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="updated">Sort: last updated</option>
            <option value="priority">Sort: priority</option>
            <option value="id">Sort: newest</option>
          </select>
          {filtered && <button type="button" className="link" onClick={clear}>Clear</button>}
          <span className="count">{cases ? `${shown.length} of ${cases.length}` : ""}</span>
        </div>

        {loadError ? <div className="card-body"><Notice tone="error">Could not load cases: {loadError}</Notice></div>
          : !cases ? <Loading rows={6} label="Loading cases" />
          : cases.length === 0 ? (
            <Empty icon={FolderOpen} title="No cases yet.">
              {can.createCase(user) ? "Raise the first one above — the agent will take it from there." : "Cases raised by requesters will appear here."}
            </Empty>)
          : shown.length === 0 ? (
            <Empty icon={SearchX} title="No cases match these filters">
              <button className="link" onClick={clear}>Clear filters</button>
            </Empty>)
          : (
            <div className="table-wrap">
              <table className="table" data-testid="case-table">
                <thead><tr>
                  <th>ID</th><th>Title</th><th>Status</th>
                  <th title={PRIORITY_RULE}><span className="row" style={{ gap: 4 }}>Priority <ArrowDownUp size={11} /></span></th>
                  <th>Category</th>{staff && <th>Requester</th>}<th>Agent</th><th>Updated</th>
                </tr></thead>
                <tbody>
                  {shown.map((c) => (
                    <tr key={c.id} className="clickable" data-testid={`case-row-${c.id}`} tabIndex={0}
                        onClick={() => go({ page: "case", caseId: c.id })}
                        onKeyDown={(e) => e.key === "Enter" && go({ page: "case", caseId: c.id })}>
                      <td className="id">#{c.id}</td>
                      <td className="title-cell"><div className="truncate" style={{ maxWidth: 380 }} title={c.title}>{c.title}</div></td>
                      <td><StatusBadge status={c.status} /></td>
                      <td><Priority level={priorityOf(c)} /></td>
                      <td>{c.category ? <span style={{ textTransform: "capitalize" }}>{c.category}</span> : <span className="muted">—</span>}</td>
                      {staff && <td className="nowrap"><span className="who-inline"><Avatar size="sm" name={nameOf(c.requester_id)} seed={c.requester_id} />{nameOf(c.requester_id)}</span></td>}
                      <td><AgentState c={c} /></td>
                      <td className="nowrap muted" title={when(c.updated_at)}>{ago(c.updated_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </section>
    </div>
  );
}

export function AgentState({ c, testid }) {
  const s = c.agent_status;
  const Icon = s === "failed" ? AlertCircle : s === "running" || s === "pending" ? Loader2 : null;
  return (
    <span className={`agent-state ${s}`}>
      {Icon && <Icon className={s === "running" ? "spin" : ""} />}<span data-testid={testid}>{s}</span>
    </span>
  );
}
