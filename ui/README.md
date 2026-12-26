# MediOrchestrate UI — Launch Instructions

This is a single static file (`index.html`, no build step, no framework, no
external CDN dependency) that talks directly to your real running
MediOrchestrate FastAPI backend. It does not simulate, mock, or animate
anything that didn't actually happen — every pipeline stage, agent status,
finding, and proposal shown comes from the real JSON returned by your API.

## What it calls

- `POST /requests` — the real Intent Parser → Orchestrator → Agent flow
- `POST /appointments/{id}/approve` and `/reject` — the real Approval Agent,
  via the same isolated endpoints your backend already exposes (never through
  the LLM/Orchestrator path)
- `GET /patients` — to let you browse real patient IDs instead of guessing one

## Option A (recommended) — serve it from FastAPI itself, same origin

This avoids any CORS configuration entirely, since the UI and the API are
then served from the same `http://localhost:8000` origin.

1. Copy this `ui/` folder into your project root, so you have:
   ```
   MediOrchestrate/
     ui/
       index.html
       README.md
     main.py
     ...
   ```
2. Apply the small patch below to `main.py` (see the chat message for the
   exact diff — two lines added, nothing existing changed).
3. Start the backend as usual:
   ```powershell
   uvicorn main:app --reload
   ```
4. Open: **http://localhost:8000/ui/index.html**

## Option B — keep the UI fully separate (no main.py change)

If you'd rather not touch `main.py` at all, serve the UI from any static
file server on its own port, e.g.:

```powershell
cd ui
python -m http.server 5500
```

Then open **http://localhost:5500**. You will need to enable CORS on the
FastAPI app for this option to work (see the CORS patch in the chat
message) — a browser blocks cross-origin `fetch()` calls by default.

## Using it

1. Confirm the "Backend" field in the header matches where `uvicorn` is
   running (defaults to `http://localhost:8000`).
2. Type a request, or click one of the example chips, or click "Load from
   GET /patients" to find a real patient ID to reference.
3. Click "Send request". The Execution Pipeline and Result panels populate
   from the real API response.
4. If the result is a `proposed` appointment, Approve/Reject buttons appear
   and call the real approval endpoints directly.
