import { useEffect, useState } from "react";
import {
  AlertOctagon, ArrowRight, Bell, BotOff, CheckCircle2, ClipboardCheck, FileText, FolderOpen, GitCompare,
  GitPullRequest, Plus, Tags, Ticket, UserCheck,
} from "lucide-react";
import { api, can } from "../api.js";
import {
  Badge, Button, Card, Empty, Loading, Notice, PageHeader, Priority, StatusBadge, STATUS, STATUS_ORDER,
  CATEGORIES, ago, priorityOf,
} from "../components/ui.jsx";

export const APPROVAL_META = {
  prd: { label: "PRD approval", icon: FileText },
  reclassification: { label: "Reclassification", icon: Tags },
  conflict: { label: "Requirement conflict", icon: GitCompare },
  pr: { label: "Pull request review", icon: GitPullRequest },
};

// Operational overview. Everything shown is computed from the same API calls the other screens use.
export default function Overview({ user, users, token, go }) {
  const staff = can.seeStaffViews(user);
  const [cases, setCases] = useState(null);
  const [approvals, setApprovals] = useState(staff ? null : []);
  const [tickets, setTickets] = useState(staff ? null : []);
  const [notes, setNotes] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    const fail = (e) => setError(e.message);
    api("/api/cases", { token }).then(setCases).catch(fail);
    api("/api/notifications", { token }).then(setNotes).catch(() => setNotes([]));
    if (staff) {
      api("/api/approvals", { token }).then(setApprovals).catch(() => setApprovals([]));
      api("/api/tickets", { token }).then(setTickets).catch(() => setTickets([]));
    }
  }, [token, staff]);

  const nameOf = (id) => users.find((u) => u.id === id)?.name || `user ${id}`;
  const first = user.name.split(" ")[0];
  const loading = !cases || approvals === null || tickets === null;

  const header = (
    <PageHeader title={`Good to see you, ${first}`}
                sub={staff ? "What needs attention across all cases right now." : "Where your requests stand right now."}
                actions={can.createCase(user) && (
                  <Button variant="primary" icon={Plus} data-testid="overview-new-case" onClick={() => go({ page: "cases" })}>New case</Button>)} />
  );
  if (error) return <>{header}<Notice tone="error">Could not load the overview: {error}</Notice></>;
  if (loading) return <>{header}<div className="metrics">{[0, 1, 2, 3].map((i) => <div key={i} className="card"><Loading rows={2} /></div>)}</div></>;

  const open = cases.filter((c) => c.status !== "closed");
  const byStatus = Object.fromEntries(STATUS_ORDER.map((s) => [s, cases.filter((c) => c.status === s).length]));
  const failed = cases.filter((c) => c.agent_status === "failed");
  const openTickets = tickets.filter((t) => t.status !== "done");
  const blocked = tickets.filter((t) => t.status === "blocked");
  const waitingOnMe = cases.filter((c) => c.status === "awaiting_validation" && c.requester_id === user.id);

  const metrics = staff ? [
    { key: "open", label: "Open cases", icon: FolderOpen, value: open.length, foot: `${cases.length} in total`,
      to: { page: "cases", filter: "open" } },
    { key: "approvals", label: "Awaiting your decision", icon: ClipboardCheck, value: approvals.length,
      foot: approvals.length ? `Oldest requested ${ago(approvals[0].created_at)}` : "Inbox is clear", to: { page: "inbox" } },
    { key: "escalated", label: "Escalated", icon: AlertOctagon, value: byStatus.escalated, alert: byStatus.escalated > 0,
      foot: `${failed.length} agent turn${failed.length === 1 ? "" : "s"} failed`, to: { page: "cases", filter: "escalated" } },
    { key: "tickets", label: "Open tickets", icon: Ticket, value: openTickets.length,
      foot: blocked.length ? `${blocked.length} blocked` : "None blocked", to: { page: "tickets" } },
  ] : [
    { key: "open", label: "Open requests", icon: FolderOpen, value: open.length, foot: `${cases.length} raised in total`,
      to: { page: "cases", filter: "open" } },
    { key: "validate", label: "Waiting on you", icon: UserCheck, value: waitingOnMe.length,
      foot: "Confirm whether a fix solved it", to: { page: "cases", filter: "awaiting_validation" } },
    { key: "failed", label: "Agent needs a retry", icon: BotOff, value: failed.length, alert: failed.length > 0,
      foot: "Your input is saved", to: { page: "cases", filter: "attention" } },
    { key: "closed", label: "Resolved", icon: CheckCircle2, value: byStatus.closed, foot: "Closed after your confirmation",
      to: { page: "cases", filter: "closed" } },
  ];

  const recent = [...cases].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 6);
  const maxCat = Math.max(1, ...CATEGORIES.map((k) => cases.filter((c) => c.category === k).length));
  const unclassified = cases.filter((c) => !c.category).length;

  return (
    <div data-testid="overview">
      {header}
      <div className="metrics">
        {metrics.map((m) => (
          <button key={m.key} className={`card metric clickable ${m.alert ? "alert" : ""}`} data-testid={`metric-${m.key}`}
                  onClick={() => go(m.to)}>
            <div className="metric-top"><m.icon />{m.label}</div>
            <div className="metric-value">{m.value}</div>
            <div className="metric-foot">{m.foot}</div>
          </button>
        ))}
      </div>

      <div className="grid-dash">
        <div className="stack">
          <Card title="Case pipeline" hint={`${cases.length} case${cases.length === 1 ? "" : "s"} by workflow stage`}>
            {cases.length === 0 ? <Empty compact title="No cases yet" icon={FolderOpen}>Cases appear here as soon as someone raises one.</Empty> : (<>
              <div className="pipeline" role="img" aria-label="Cases by status">
                {STATUS_ORDER.filter((s) => byStatus[s]).map((s) => (
                  <span key={s} title={`${STATUS[s].label}: ${byStatus[s]}`} style={{ flex: byStatus[s], background: STATUS[s].color }} />
                ))}
              </div>
              <div className="legend">
                {STATUS_ORDER.map((s) => (
                  <button key={s} className="legend-item"
                          onClick={() => go({ page: "cases", filter: s })}>
                    <span className="sw" style={{ background: STATUS[s].color }} />{STATUS[s].label}<span className="v">{byStatus[s]}</span>
                  </button>
                ))}
              </div>
            </>)}
          </Card>

          <Card title="Recently updated" bodyClass="tight"
                right={<button className="link" onClick={() => go({ page: "cases" })}>All cases <ArrowRight /></button>}>
            {recent.length === 0 ? <Empty compact title="Nothing yet" /> : (
              <div className="table-wrap">
                <table className="table" data-testid="recent-cases">
                  <thead><tr><th>ID</th><th>Title</th><th>Status</th><th>Priority</th>{staff && <th>Requester</th>}<th>Updated</th></tr></thead>
                  <tbody>{recent.map((c) => (
                    <tr key={c.id} className="clickable" onClick={() => go({ page: "case", caseId: c.id })}>
                      <td className="id">#{c.id}</td>
                      <td className="title-cell"><div className="truncate" style={{ maxWidth: staff ? 250 : 400 }}>{c.title}</div></td>
                      <td><StatusBadge status={c.status} /></td>
                      <td><Priority level={priorityOf(c)} /></td>
                      {staff && <td className="nowrap">{nameOf(c.requester_id)}</td>}
                      <td className="nowrap muted">{ago(c.updated_at)}</td>
                    </tr>))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>

        <div className="stack">
          <Card title="Needs your attention" bodyClass="tight">
            <Attention staff={staff} approvals={approvals} failed={failed} waitingOnMe={waitingOnMe} go={go} />
          </Card>
          <Card title="By category">
            <div className="bars">
              {CATEGORIES.map((k) => {
                const n = cases.filter((c) => c.category === k).length;
                return (
                  <div key={k} className="bar-row"><span className="label">{k}</span>
                    <span className="bar-track"><span className="bar-fill" style={{ display: "block", width: `${(n / maxCat) * 100}%` }} /></span>
                    <span className="v">{n}</span></div>
                );
              })}
              {unclassified > 0 && <p className="small muted">{unclassified} not classified yet</p>}
            </div>
          </Card>
          <Card title="Notifications" bodyClass="tight"
                right={<button className="link" onClick={() => go({ page: "inbox" })}>View all <ArrowRight /></button>}>
            {notes === null ? <Loading rows={3} /> : notes.length === 0 ? <Empty compact icon={Bell} title="No notifications" /> : (
              <div className="list">
                {notes.slice(0, 4).map((n) => (
                  <button key={n.id} className="list-item clickable" onClick={() => go(n.case_id ? { page: "case", caseId: n.case_id } : { page: "inbox" })}>
                    {n.is_read ? <span className="read-spacer" /> : <span className="unread-dot" title="Unread" />}
                    <div className="li-main"><div className="small clamp-2" style={{ color: "var(--text)" }}>{n.body}</div>
                      <div className="li-sub">{ago(n.created_at)}</div></div>
                  </button>
                ))}
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}

function Attention({ staff, approvals, failed, waitingOnMe, go }) {
  const items = staff
    ? [...approvals.slice(0, 5).map((a) => ({
        key: `a${a.id}`, icon: APPROVAL_META[a.approval_type]?.icon || ClipboardCheck,
        title: a.case_title, sub: `${APPROVAL_META[a.approval_type]?.label || a.approval_type} · case #${a.case_id} · ${ago(a.created_at)}`,
        to: { page: "inbox" }, badge: <Badge tone="warning">decide</Badge> })),
       ...failed.slice(0, 3).map((c) => ({ key: `f${c.id}`, icon: BotOff, title: c.title, sub: `Agent turn failed · case #${c.id}`,
        to: { page: "case", caseId: c.id }, badge: <Badge tone="danger">retry</Badge> }))]
    : [...waitingOnMe.map((c) => ({ key: `v${c.id}`, icon: UserCheck, title: c.title, sub: `Confirm the outcome · case #${c.id}`,
        to: { page: "case", caseId: c.id }, badge: <Badge tone="warning">validate</Badge> })),
       ...failed.map((c) => ({ key: `f${c.id}`, icon: BotOff, title: c.title, sub: `Agent could not run · case #${c.id}`,
        to: { page: "case", caseId: c.id }, badge: <Badge tone="danger">retry</Badge> }))];
  if (items.length === 0) {
    return <Empty compact icon={CheckCircle2} title="All clear">{staff ? "No decisions or failed agent turns waiting." : "Nothing needs your input right now."}</Empty>;
  }
  return (
    <div className="list" data-testid="attention">
      {items.map((it) => (
        <button key={it.key} className="list-item clickable" onClick={() => go(it.to)}>
          <span className="li-icon"><it.icon /></span>
          <div className="li-main"><div className="li-title truncate">{it.title}</div><div className="li-sub">{it.sub}</div></div>
          {it.badge}
        </button>
      ))}
    </div>
  );
}
