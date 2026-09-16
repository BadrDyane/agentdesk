# AgentDesk operator frontend

This directory contains the React 19.2.4 and Vite 8 operator interface for the AgentDesk demo. It displays the dashboard, structured conversation traces, escalation queue, and knowledge-base manager.

## Configuration

```powershell
Copy-Item .env.example .env
```

Set `VITE_OPERATOR_BEARER_TOKEN` to the same strong value configured as `OPERATOR_BEARER_TOKEN` in `backend/.env`.

Vite embeds this token in the browser bundle. Use the frontend only in a trusted local/operator-demo context; it is not production multi-user authentication, RBAC, or secure browser-side secret storage.

## Commands

```powershell
npm ci
npm run dev
npm run lint
npm run build
```

The development frontend expects the backend at `http://localhost:8000` and serves at `http://localhost:5173` by default. See the [root README](../README.md) for backend setup, demo scope, and verification.
