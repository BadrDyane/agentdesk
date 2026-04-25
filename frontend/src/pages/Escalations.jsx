import { useEffect, useState } from "react";
import { fetchJSON, postJSON } from "../api/client";
import "../styles/escalations.css";

export default function Escalations() {
  const [escalations, setEscalations] = useState([]);
  const [selected, setSelected] = useState(null);
  const [response, setResponse] = useState("");
  const [sending, setSending] = useState(false);

  const load = () => {
    fetchJSON("/api/escalations/").then(setEscalations).catch(console.error);
  };

  useEffect(() => { load(); }, []);

  const handleResolve = async (id, dismiss = false) => {
    if (!response.trim() && !dismiss) return;
    setSending(true);
    try {
      await postJSON(`/api/escalations/${id}/resolve`, {
        response: response || "(dismissed)",
        dismiss,
      });
      setSelected(null);
      setResponse("");
      load();
    } catch (e) {
      alert("Error: " + e.message);
    }
    setSending(false);
  };

  return (
    <div className="escalations-page">
      <h2>Escalation Queue</h2>
      <div className="esc-grid">
        <ul className="esc-list">
          {escalations.map((esc) => (
            <li
              key={esc.id}
              className={`esc-item ${selected?.id === esc.id ? "active" : ""} esc-${esc.status}`}
              onClick={() => { setSelected(esc); setResponse(esc.draft_response || ""); }}
            >
              <div className="esc-item-header">
                <span className="esc-subject">{esc.ticket_subject || "Ticket"}</span>
                <span className={`badge badge-${esc.status}`}>{esc.status}</span>
              </div>
              <span className="esc-email">{esc.ticket_email}</span>
              <span className="esc-reason">{esc.reasoning_summary}</span>
            </li>
          ))}
          {escalations.length === 0 && (
            <p className="muted" style={{ padding: 16 }}>No escalations.</p>
          )}
        </ul>

        {selected && (
          <div className="esc-detail card">
            <h3>{selected.ticket_subject}</h3>
            <p className="esc-email">{selected.ticket_email}</p>
            <div className="esc-meta">
              <span className={`badge badge-${selected.status}`}>{selected.status}</span>
              {selected.confidence && (
                <span>Confidence: {(selected.confidence * 100).toFixed(1)}%</span>
              )}
              
                < a 
                href={`#/tickets/${selected.conversation_id}`}
                style={{ color: "var(--accent)", fontSize: 12 }}
              >
                View trace
              </a>
            </div>
            <div className="esc-section">
              <label>Reason for escalation</label>
              <p>{selected.reasoning_summary}</p>
            </div>
            {selected.status === "open" || selected.status === "in_progress" ? (
              <>
                <div className="esc-section">
                  <label>Response (pre-filled with AI draft)</label>
                  <textarea
                    value={response}
                    onChange={(e) => setResponse(e.target.value)}
                    rows={8}
                  />
                </div>
                <div className="esc-actions">
                  <button
                    className="btn btn-primary"
                    onClick={() => handleResolve(selected.id)}
                    disabled={sending || !response.trim()}
                  >
                    {sending ? "Sending…" : "Send & Resolve"}
                  </button>
                  <button
                    className="btn btn-muted"
                    onClick={() => handleResolve(selected.id, true)}
                    disabled={sending}
                  >
                    Dismiss
                  </button>
                </div>
              </>
            ) : (
              <div className="esc-section">
                <label>Resolved response</label>
                <p>{selected.resolved_response}</p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}