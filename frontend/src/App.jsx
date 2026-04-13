import { useEffect, useState } from "react";
import "./App.css";

const API_BASE = "http://localhost:8000";

function StatusDot({ status }) {
  let color;
  if (status === "ok") color = "var(--ok)";
  else if (status === "not_probed") color = "var(--muted)";
  else color = "var(--err)";
  return <span className="dot" style={{ backgroundColor: color }} />;
}

export default function App() {
  const [health, setHealth] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetch(`${API_BASE}/health`)
      .then((r) => r.json())
      .then(setHealth)
      .catch((e) => setError(e.message));
  }, []);

  return (
    <div className="app">
      <header>
        <h1>AgentDesk</h1>
        <p className="tag">Agentic customer support operations</p>
      </header>

      <section className="card">
        <h2>System health</h2>
        {error && <p className="err">Failed to reach backend: {error}</p>}
        {!error && !health && <p className="muted">Loading…</p>}
        {health && (
          <ul className="checks">
            <li>
              <StatusDot status={health.status} />
              <span>Overall</span>
              <code>{health.status}</code>
            </li>
            <li>
              <StatusDot status={health.db} />
              <span>PostgreSQL</span>
              <code>{health.db}</code>
            </li>
            <li>
              <StatusDot status={health.chroma} />
              <span>ChromaDB</span>
              <code>{health.chroma}</code>
            </li>
          </ul>
        )}
      </section>
    </div>
  );
}