// Every backend call goes through this one function. The server checks the token on every request;
// hiding buttons in the UI is only a convenience - the backend is the real authority.
export async function api(path, { method = "GET", body, token } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers["X-User-Token"] = token;
  const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = Array.isArray(data?.detail) ? data.detail.map((d) => d.msg).join("; ") : data?.detail;
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return data;
}

// SQLite stores UTC "YYYY-MM-DD HH:MM:SS"; show it in India time.
export function when(ts) {
  if (!ts) return "";
  const d = new Date(ts.replace(" ", "T") + "Z");
  return d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });
}

// What the UI offers each role (mirror of backend permissions; display only).
export const can = {
  createCase: (u) => ["requester", "pm", "admin"].includes(u.role),
  seeStaffViews: (u) => ["pm", "engineer", "admin"].includes(u.role),   // trace, inbox, tickets
  updateTickets: (u) => ["pm", "engineer", "admin"].includes(u.role),
  admin: (u) => u.role === "admin",
};
