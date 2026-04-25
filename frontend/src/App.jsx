import { useEffect, useState } from "react";
import "./App.css";
import Dashboard from "./pages/Dashboard";
import ConversationDetail from "./pages/ConversationDetail";
import TicketDetail from "./pages/TicketDetail";
import Escalations from "./pages/Escalations";
import KBManager from "./pages/KBManager";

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

  const convMatch = hash.match(/^#\/conversations\/(.+)$/);
  const ticketMatch = hash.match(/^#\/tickets\/(.+)$/);

  let page = "dashboard";
  if (convMatch) page = "conversation";
  else if (ticketMatch) page = "ticket";
  else if (hash === "#/escalations") page = "escalations";
  else if (hash === "#/kb") page = "kb";

  return (
    <div className="app-shell">
      <nav className="topbar">
        <a href="#/" className="logo">AgentDesk</a>
        <div className="nav-links">
          <a href="#/" className={page === "dashboard" ? "active" : ""}>
            Dashboard
          </a>
          <a href="#/escalations" className={page === "escalations" ? "active" : ""}>
            Escalations
          </a>
          <a href="#/kb" className={page === "kb" ? "active" : ""}>
            KB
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
        {page === "conversation" && (
          <ConversationDetail conversationId={convMatch[1]} />
        )}
        {page === "ticket" && (
          <TicketDetail ticketId={ticketMatch[1]} />
        )}
        {page === "escalations" && <Escalations />}
        {page === "kb" && <KBManager />}
        {page === "dashboard" && <Dashboard />}
      </main>
    </div>
  );
}