import { useEffect, useState } from "react";
import { fetchJSON } from "../api/client";
import "../styles/conversation.css";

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

export default function ConversationDetail({ conversationId }) {
  const [conv, setConv] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!conversationId) return;
    fetchJSON(`/api/conversations/${conversationId}`)
      .then(setConv)
      .catch((e) => setError(e.message));
  }, [conversationId]);

  if (error) return <p className="err">Error: {error}</p>;
  if (!conv) return <p className="muted">Loading conversation…</p>;

  return (
    <div className="conv-detail">
      <header className="conv-header">
        <h2>Conversation</h2>
        <div className="conv-meta">
          <span className={`badge badge-${conv.final_decision || conv.status}`}>
            {conv.final_decision || conv.status}
          </span>
          <span>Cost: ${conv.total_cost_usd.toFixed(6)}</span>
          <span>
            {conv.total_tokens_in + conv.total_tokens_out} tokens
          </span>
          <span>{conv.latency_ms}ms</span>
          {conv.confidence && (
            <span>Confidence: {(conv.confidence * 100).toFixed(1)}%</span>
          )}
        </div>
      </header>

      <section className="steps-timeline">
        {conv.steps.map((step) => (
          <div key={step.id} className={`step step-${step.step_type}`}>
            <div className="step-header">
              <span className="step-icon">{STEP_ICONS[step.step_type]}</span>
              <span className="step-type">{step.step_type}</span>
              <span className="step-index">#{step.step_index}</span>
              {step.model && <span className="step-model">{step.model}</span>}
              {step.cost_usd > 0 && (
                <span className="step-cost">${step.cost_usd.toFixed(6)}</span>
              )}
              {step.latency_ms > 0 && (
                <span className="step-latency">{step.latency_ms}ms</span>
              )}
            </div>
            <div className="step-body">
              {step.step_type === "classify" && (
                <div className="step-classify">
                  <span className="badge">{step.output.category}</span>
                  <span className="badge">{step.output.urgency}</span>
                  <span className="badge">{step.output.sentiment}</span>
                  <p className="step-reasoning">{step.output.reasoning}</p>
                </div>
              )}
              {step.step_type === "plan" && (
                <div className="step-plan">
                  {step.output.action_type === "tool" ? (
                    <p>
                      → Call <strong>{step.output.tool_name}</strong>(
                      {JSON.stringify(step.output.tool_args)})
                    </p>
                  ) : (
                    <p>→ Ready to respond</p>
                  )}
                  <p className="step-reasoning">{step.output.reasoning}</p>
                </div>
              )}
              {step.step_type === "tool_call" && (
                <div className="step-tool">
                  <p>
                    <strong>{step.input.tool_name}</strong>(
                    {JSON.stringify(step.input.tool_args)})
                  </p>
                  {step.output.error ? (
                    <pre className="err">{step.output.error}</pre>
                  ) : (
                    <details>
                      <summary>Result</summary>
                      <pre>{JSON.stringify(step.output.result, null, 2)}</pre>
                    </details>
                  )}
                </div>
              )}
              {step.step_type === "draft" && (
                <div className="step-draft">
                  <blockquote>{step.output.response_text}</blockquote>
                </div>
              )}
              {step.step_type === "validate" && (
                <div className="step-validate">
                  <span className={`badge ${step.output.passed ? "badge-green" : "badge-red"}`}>
                    {step.output.passed ? "Passed" : "Failed"}
                  </span>
                  {step.output.n_violations > 0 && (
                    <span>{step.output.n_violations} violation(s)</span>
                  )}
                </div>
              )}
              {step.step_type === "score" && (
                <div className="step-score">
                  <span>Classifier: {step.output.classifier}</span>
                  <span>Retrieval: {step.output.retrieval}</span>
                  <span>Validation: {step.output.validation}</span>
                  <span>Multiplier: {step.output.category_multiplier}×</span>
                  <span>
                    <strong>Final: {(step.output.final_score * 100).toFixed(1)}%</strong>
                  </span>
                </div>
              )}
              {step.step_type === "route" && (
                <div className="step-route">
                  <span
                    className={`badge ${
                      step.output.action === "autonomous_send"
                        ? "badge-green"
                        : "badge-orange"
                    }`}
                  >
                    {step.output.action === "autonomous_send"
                      ? "Auto-send"
                      : "Escalate"}
                  </span>
                  <p className="step-reasoning">{step.output.reason}</p>
                </div>
              )}
            </div>
          </div>
        ))}
      </section>
    </div>
  );
}