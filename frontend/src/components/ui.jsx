// Small, reusable building blocks shared by every screen. No UI library: just React + styles.css.
import {
  AlertCircle, AlertTriangle, Bot, CheckCircle2, Info, Inbox as InboxIcon, Loader2, X,
} from "lucide-react";

// ---------- shared vocabulary (one place, so every screen labels things the same way) ----------
export const STATUS = {
  gathering:             { label: "gathering",             tone: "neutral", color: "#a7a49b" },
  investigating:         { label: "investigating",         tone: "info",    color: "#5d81ad" },
  defining_requirements: { label: "defining requirements", tone: "violet",  color: "#8676b4" },
  awaiting_approval:     { label: "awaiting approval",     tone: "warning", color: "#cf9a3f" },
  in_delivery:           { label: "in delivery",           tone: "info",    color: "#3b5f8a" },
  awaiting_validation:   { label: "awaiting validation",   tone: "warning", color: "#e0bb73" },
  escalated:             { label: "escalated",             tone: "danger",  color: "#b0432f" },
  closed:                { label: "closed",                tone: "success", color: "#7fae92" },
};
export const STATUS_ORDER = Object.keys(STATUS);
export const CATEGORIES = ["bug", "config", "feature", "enhancement", "duplicate"];

// There is no stored priority field. Priority is DERIVED from real case state so the list can be triaged:
//   high   = escalated, or the agent's last turn failed (a person must act)
//   medium = waiting on a human decision or validation
//   low    = everything else (agent working / done)
export const PRIORITY_RULE = "Derived from case state: escalated or agent failed = high; " +
  "waiting on a human decision = medium; otherwise low.";
export function priorityOf(c) {
  if (c.status === "escalated" || c.agent_status === "failed") return "high";
  if (["awaiting_approval", "awaiting_validation"].includes(c.status)) return "medium";
  return "low";
}
export const PRIORITY_RANK = { high: 0, medium: 1, low: 2 };

export function initials(name = "") {
  const words = name.replace(/\(.*?\)/g, " ").split(/\s+/).filter((w) => /^[A-Za-z]/.test(w));
  return words.slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";
}
export const ROLE_LABEL = { requester: "Requester", pm: "Product manager", engineer: "Engineer", admin: "Administrator" };
const AVATAR_COLORS = ["#5f7a6c", "#6d6a8c", "#8a6a55", "#5b7590", "#7a6b4f", "#6b7a5a"];
export function avatarColor(seed = 0) { return AVATAR_COLORS[Math.abs(Number(seed) || 0) % AVATAR_COLORS.length]; }

// "3 min ago" style relative time for UTC "YYYY-MM-DD HH:MM:SS" strings.
export function ago(ts) {
  if (!ts) return "";
  const t = new Date(ts.replace(" ", "T") + "Z").getTime();
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 30) return `${Math.floor(s / 86400)} d ago`;
  return new Date(t).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium" });
}

// ---------- components ----------
export function Badge({ tone = "neutral", dot, icon: Icon, className = "", children, ...rest }) {
  return (
    <span className={`badge ${tone} ${className}`} {...rest}>
      {dot && <span className="dot" />}{Icon && <Icon />}{children}
    </span>
  );
}

export function StatusBadge({ status, ...rest }) {
  const s = STATUS[status] || { label: (status || "").replaceAll("_", " "), tone: "neutral" };
  return <Badge tone={s.tone} dot {...rest}>{s.label}</Badge>;
}

export function Priority({ level }) {
  return (
    <span className={`prio ${level}`} title={PRIORITY_RULE}>
      <span className="prio-bars"><i /><i /><i /></span>{level}
    </span>
  );
}

export function Avatar({ name, seed, agent, size }) {
  if (agent) return <span className={`avatar agent ${size || ""}`} aria-hidden="true"><Bot /></span>;
  return <span className={`avatar ${size || ""}`} style={{ background: avatarColor(seed) }} aria-hidden="true">{initials(name)}</span>;
}

export function Card({ title, hint, right, children, className = "", bodyClass = "", foot, ...rest }) {
  return (
    <section className={`card ${className}`} {...rest}>
      {(title || right) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}{hint && <span className="hint">{hint}</span>}
          {right && <div className="right">{right}</div>}
        </header>
      )}
      <div className={`card-body ${bodyClass}`}>{children}</div>
      {foot && <footer className="card-foot">{foot}</footer>}
    </section>
  );
}

export function PageHeader({ title, sub, actions }) {
  return (
    <div className="page-head">
      <div><h1>{title}</h1>{sub && <p className="sub">{sub}</p>}</div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  );
}

const NOTICE_ICON = { info: Info, success: CheckCircle2, error: AlertCircle, warning: AlertTriangle };
export function Notice({ tone = "info", children, onClose, ...rest }) {
  const Icon = NOTICE_ICON[tone];
  return (
    <div className={`notice ${tone}`} role={tone === "error" ? "alert" : "status"} {...rest}>
      <Icon /><div>{children}</div>
      {onClose && <button className="close" onClick={onClose} aria-label="Dismiss"><X size={14} /></button>}
    </div>
  );
}

export function Empty({ icon: Icon = InboxIcon, title, children, compact, ...rest }) {
  return (
    <div className={`empty ${compact ? "compact" : ""}`} {...rest}>
      <div className="empty-icon"><Icon /></div>
      <div className="title">{title}</div>
      {children && <div className="desc">{children}</div>}
    </div>
  );
}

export function Loading({ rows = 4, label = "Loading" }) {
  return (
    <div className="loading-rows" aria-busy="true" aria-label={label}>
      {Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton" style={{ width: `${90 - (i % 3) * 18}%` }} />)}
    </div>
  );
}

export function Spinner({ size = 14 }) {
  return <Loader2 className="spin" size={size} aria-hidden="true" />;
}

export function Button({ variant = "", size = "", icon: Icon, busy, children, className = "", ...rest }) {
  return (
    <button className={`btn ${variant} ${size} ${className}`} {...rest}>
      {busy ? <Spinner /> : Icon && <Icon />}{children}
    </button>
  );
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(({ key, label, icon: Icon, count }) => (
        <button key={key} role="tab" aria-selected={value === key} data-testid={`tab-${key}`}
                className={`tab ${value === key ? "active" : ""}`} onClick={() => onChange(key)}>
          {Icon && <Icon />}{label}{count != null && <span className="muted num">{count}</span>}
        </button>
      ))}
    </div>
  );
}
