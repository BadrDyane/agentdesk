import { useEffect, useState } from "react";
import "./App.css";
import Dashboard from "./pages/Dashboard";
import ConversationDetail from "./pages/ConversationDetail";
import TicketDetail from "./pages/TicketDetail";

function StatusDot({ status }) {
  let color;
  if (status === "ok") color = "var(--ok)";
  else if (status === "not_probed") color = "var(--muted)";
  else color = "var(--err)";
  return <span className="dot" style={{ backgroundColor: color }} />;
}

function useHashRoute() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const handler = () => setHash(window.location.hash);
    window.addEventListener("hashchange", handler);
    return () => window.removeEventListener("hashchange", handler);
  }, []);
  return hash;
}

export default function App() {
  const hash = useHashRoute();
  const [health, setHealth] = useState(null);

  useEffect(() => {
    fetch("http://localhost:8000/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => {});
  }, []);

  // Simple hash routing
  const convMatch = hash.match(/^#\/conversations\/(.+)$/);
  const ticketMatch = hash.match(/^#\/tickets\/(.+)$/);

  return (
    <div className="app-shell">
      <nav className="topbar">
        <a href="#/" className="logo">AgentDesk</a>
        <div className="nav-links">
          <a href="#/" className={!hash || hash === "#/" ? "active" : ""}>
            Dashboard
          </a>
        </div>
        {health && (
          <div className="health-indicator">
            <StatusDot status={health.status} />
            <span>{health.status}</span>
          </div>
        )}
      </nav>

      <main className="main-content">
        {convMatch ? (
          <ConversationDetail conversationId={convMatch[1]} />
        ) : ticketMatch ? (
          <TicketDetail ticketId={ticketMatch[1]} />
        ) : (
          <Dashboard />
        )}
      </main>
    </div>
  );
}