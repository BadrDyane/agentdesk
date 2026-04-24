import { useEffect, useState } from "react";
import { fetchJSON } from "../api/client";
import { subscribeDashboard } from "../api/sse";
import "../styles/dashboard.css";

const STEP_ICONS = {
  classify: "🏷️",
  plan: "🧠",
  tool_call: "🔧",
  draft: "✏️",
  validate: "✅",
  score: "📊",
  route: "🔀",
  error: "❌",
  terminate: "⛔",
};

export default function Dashboard() {
  const [events, setEvents] = useState([]);
  const [tickets, setTickets] = useState([]);

  useEffect(() => {
    fetchJSON("/api/tickets/?limit=20").then(setTickets).catch(console.error);
  }, []);

  useEffect(() => {
    const unsub = subscribeDashboard((event) => {
      setEvents((prev) => [event, ...prev].slice(0, 100));

      if (event.type === "conversation_completed") {
        fetchJSON("/api/tickets/?limit=20").then(setTickets).catch(console.error);
      }
    });
    return unsub;
  }, []);

  return (
    <div className="dashboard">
      <div className="dashboard-grid">
        <section className="card live-feed">
          <h2>Live feed</h2>
          {events.length === 0 && (
            <p className="muted">Waiting for events… Submit a ticket to see activity.</p>
          )}
          <ul className="event-list">
            {events.map((evt, i) => (
              <li key={i} className={`event-item event-${evt.type}`}>
                <span className="event-icon">
                  {evt.type === "step_completed"
                    ? STEP_ICONS[evt.step_type] || "•"
                    : evt.type === "conversation_started"
                    ? "🚀"
                    : evt.type === "conversation_completed"
                    ? evt.decision === "autonomous_send"
                      ? "✅"
                      : "⚠️"
                    : "•"}
                </span>
                <div className="event-body">
                  <span className="event-type">{evt.type}</span>
                  {evt.step_type && (
                    <span className="event-detail">{evt.step_type}</span>
                  )}
                  {evt.tool_name && (
                    <span className="event-detail">→ {evt.tool_name}</span>
                  )}
                  {evt.category && (
                    <span className="event-detail">
                      {evt.category} / {evt.urgency} / {evt.sentiment}
                    </span>
                  )}
                  {evt.decision && (
                    <span
                      className={`badge ${
                        evt.decision === "autonomous_send"
                          ? "badge-green"
                          : "badge-orange"
                      }`}
                    >
                      {evt.decision === "autonomous_send" ? "Auto-sent" : "Escalated"}
                    </span>
                  )}
                  {evt.confidence !== undefined && (
                    <span className="event-detail">
                      confidence: {(evt.confidence * 100).toFixed(1)}%
                    </span>
                  )}
                  {evt.reasoning && (
                    <span className="event-reasoning">{evt.reasoning}</span>
                  )}
                </div>
                <span className="event-conv">
                  {evt.conversation_id?.slice(0, 8)}
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section className="card tickets-panel">
          <h2>Recent tickets</h2>
          <ul className="ticket-list">
            {tickets.map((t) => (
              <li key={t.id} className="ticket-item">
                <a href={`#/tickets/${t.id}`}>
                  <span
                    className={`status-dot status-${t.status}`}
                  />
                  <div>
                    <span className="ticket-subject">{t.subject}</span>
                    <span className="ticket-email">{t.customer_email}</span>
                  </div>
                  <span className={`badge badge-${t.status}`}>
                    {t.status}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}