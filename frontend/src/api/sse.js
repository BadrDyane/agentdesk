import { API_BASE, operatorAuthHeaders } from "./client";

const RECONNECT_DELAY_MS = 1000;

function waitForReconnect(signal) {
  return new Promise((resolve) => {
    const timeout = setTimeout(resolve, RECONNECT_DELAY_MS);
    signal.addEventListener("abort", () => {
      clearTimeout(timeout);
      resolve();
    }, { once: true });
  });
}

function dispatchEventBlock(block, eventNames, onEvent) {
  let eventName = "message";
  const dataLines = [];

  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) eventName = line.slice(6).trim();
    if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
  }

  if (eventNames.has(eventName) && dataLines.length > 0) {
    onEvent(JSON.parse(dataLines.join("\n")));
  }
}

async function consumeStream(path, eventNames, onEvent, signal) {
  while (!signal.aborted) {
    try {
      const response = await fetch(`${API_BASE}${path}`, {
        headers: operatorAuthHeaders(),
        signal,
      });
      if (!response.ok || !response.body) {
        throw new Error(`SSE request failed: ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (!signal.aborted) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        buffer = buffer.replaceAll("\r\n", "\n");

        let boundary = buffer.indexOf("\n\n");
        while (boundary !== -1) {
          const block = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          dispatchEventBlock(block, eventNames, onEvent);
          boundary = buffer.indexOf("\n\n");
        }
      }
    } catch (error) {
      if (error.name === "AbortError") return;
      console.warn("SSE connection lost, reconnecting...");
    }

    if (!signal.aborted) await waitForReconnect(signal);
  }
}

function subscribe(path, eventNames, onEvent) {
  const controller = new AbortController();
  void consumeStream(path, new Set(eventNames), onEvent, controller.signal);
  return () => controller.abort();
}

export function subscribeDashboard(onEvent) {
  return subscribe(
    "/api/streams/dashboard",
    ["conversation_started", "step_completed", "conversation_completed"],
    onEvent,
  );
}

export function subscribeConversation(conversationId, onEvent) {
  return subscribe(
    `/api/streams/conversations/${conversationId}`,
    ["step_completed", "conversation_completed"],
    onEvent,
  );
}
