export const API_BASE = "http://localhost:8000";

const OPERATOR_TOKEN = import.meta.env.VITE_OPERATOR_BEARER_TOKEN;

export function operatorAuthHeaders() {
  return OPERATOR_TOKEN
    ? { Authorization: `Bearer ${OPERATOR_TOKEN}` }
    : {};
}

export async function fetchJSON(path) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: operatorAuthHeaders(),
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

export async function postJSON(path, body) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: {
      ...operatorAuthHeaders(),
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}
