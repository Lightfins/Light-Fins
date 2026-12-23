---
name: run-sanlam-app
description: Start the Sanlam app locally. Use when asked to run, start, demo, or screenshot the app, or when a submit request fails.
---
Pick the backend by the UI's endpoint. Both listen on port 8084, so run exactly one:

| UI | Endpoint | Backend |
|----|----------|---------|
| Wizard (rendered by `App.tsx`) | `POST /api/generate-pdf` | `python backend/main.py` |
| Chat (`useChatFlow.js`), `index.html` prototype | `POST /api/submit-application` | `python server.py` |

Frontend: `cd frontend && npm install && npm run dev` → http://localhost:5173. Vite proxies `/api` to 8084.

Known state (2026-12-23): both submit endpoints return HTTP 500, so no UI produces a PDF. `App.tsx` mounts only the Wizard; reach `server.py` through the `index.html` prototype. Tell the user this before a demo. `python test_pdf_gen.py` does produce one. Causes and fixes are in the runbook.

After stopping `server.py`, allow about a minute before starting a backend on 8084 again.

Full runbook and troubleshooting: `directives/run_sanlam_app.md`.
