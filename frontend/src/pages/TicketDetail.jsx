import { useEffect, useState } from "react";
import { fetchJSON } from "../api/client";
import ConversationDetail from "./ConversationDetail";
import "../styles/conversation.css";

export default function TicketDetail({ ticketId }) {
  const [ticket, setTicket] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!ticketId) return;

    fetchJSON(`/api/tickets/${ticketId}`)
      .then(setTicket)
      .catch((e) => setError(e.message));

    // Fetch conversations for this ticket
    fetchJSON(`/api/conversations/by-ticket/${ticketId}`)
      .then(setConversations)
      .catch(() => setConversations([]));
  }, [ticketId]);

  if (error) return <p className="err">Error: {error}</p>;
  if (!ticket) return <p className="muted">Loading ticket…</p>;

  const latestConv = conversations.length > 0 ? conversations[0] : null;

  return (
    <div className="conv-detail">
      <header className="conv-header">
        <h2>{ticket.subject}</h2>
        <div className="conv-meta">
          <span className={`badge badge-${ticket.status}`}>{ticket.status}</span>
          <span>{ticket.customer_email}</span>
        </div>
        <p style={{ marginTop: 12, fontSize: 14, color: "var(--muted)" }}>
          {ticket.body}
        </p>
      </header>

      {latestConv ? (
        <ConversationDetail conversationId={latestConv.id} />
      ) : (
        <p className="muted">No conversation yet — agent loop may still be running.</p>
      )}
    </div>
  );
}