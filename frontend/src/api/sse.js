const API_BASE = "http://localhost:8000";

export function subscribeDashboard(onEvent) {
  const source = new EventSource(`${API_BASE}/api/streams/dashboard`);

  source.addEventListener("conversation_started", (e) => {
    onEvent(JSON.parse(e.data));
  });
  source.addEventListener("step_completed", (e) => {
    onEvent(JSON.parse(e.data));
  });
  source.addEventListener("conversation_completed", (e) => {
    onEvent(JSON.parse(e.data));
  });
  source.onerror = () => {
    console.warn("SSE connection lost, reconnecting...");
  };

  return () => source.close();
}

export function subscribeConversation(conversationId, onEvent) {
  const source = new EventSource(
    `${API_BASE}/api/streams/conversations/${conversationId}`
  );

  source.addEventListener("step_completed", (e) => {
    onEvent(JSON.parse(e.data));
  });
  source.addEventListener("conversation_completed", (e) => {
    onEvent(JSON.parse(e.data));
  });
  source.onerror = () => {
    console.warn("SSE connection lost, reconnecting...");
  };

  return () => source.close();
}