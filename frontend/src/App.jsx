import { useEffect, useState } from "react";
import { api } from "./api.js";

// Stage 0: only proves the frontend can reach the backend.
// The real screens (Cases, Case detail, Inbox, Admin) come in Stage 6.
export default function App() {
  const [health, setHealth] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api("/api/health").then(setHealth).catch((e) => setError(e.message));
  }, []);

  return (
    <main style={{ fontFamily: "system-ui", padding: 24 }}>
      <h1>CredResolve AI Agent</h1>
      {error && <p style={{ color: "crimson" }}>Backend unreachable: {error}</p>}
      {health && (
        <p>
          Backend: <b>{health.status}</b> · LLM configured: <b>{String(health.llm_configured)}</b>
        </p>
      )}
    </main>
  );
}
