# Advisor: how to integrate (for the whole team)

The advisor is finished and tested on its own (58 unit/contract tests). It talks to the backend only through the
`/api/advisor-tools/*` endpoints, using the **user's own login token**. Nothing else is needed from the backend.

## What must be true
1. **Same JWT secret.** `JWT_SECRET_KEY` (32+ characters) must be identical for backend and advisor. The advisor accepts only
   backend *access* tokens (refresh tokens are rejected).
2. **The backend must be able to import `shared/`** (repo root folder). `backend/app/routers/advisor_tools.py` imports
   `shared.contracts.advisor`, and `backend/app/main.py` registers the router without try/except, so without `shared/`
   the backend does not start. (Docker: see `docker-compose.advisor.yml`, it mounts `./shared` into the backend. Local: set `PYTHONPATH` to the repo root.)
3. **An LLM.** `LLM_PROVIDER=gemini` + `GEMINI_API_KEY` (free tier, Google AI Studio) or `LLM_PROVIDER=ollama`
   (`ollama pull llama3.2:3b`, no key). If the key is missing, `/chat` returns 503 "Advisor LLM is not configured" and `/health` shows `llm_configured: false`.
4. **The knowledge base must be loaded once:** `python -m scripts.ingest` (expects "collection now holds 71").
5. **ml-forecast must be reachable from the backend** (`FORECAST_URL`); the advisor itself never calls it.

## Option A: Docker
```
docker compose -f docker-compose.yml -f docker-compose.advisor.yml up --build
docker compose exec advisor python -m scripts.ingest
curl http://localhost:8003/health
```
Never add a Chroma server or Chroma port to compose (see `security/accepted_risks.txt`).

## Option B: no Docker (this is exactly how it was tested end to end)
Four terminals. Put the same `JWT_SECRET_KEY` in each place.
```
# 1 ml-forecast (port 8002)
cd ml-forecast ; pip install pandas numpy fastapi uvicorn
python -m uvicorn projecttt:create_app --factory --port 8002

# 2 backend (port 8000)
cd backend ; pip install -r requirements.txt
$env:DATABASE_URL="sqlite:///./local.db"; $env:JWT_SECRET_KEY="<same secret>"; $env:FORECAST_URL="http://127.0.0.1:8002"
$env:PYTHONPATH="<path to repo root>"
python -c "from app.database import Base, engine; from app import member_d_models; Base.metadata.create_all(engine)"
python -m uvicorn app.main:app --port 8000

# 3 advisor (port 8003): create advisor/.env with JWT_SECRET_KEY, CHROMA_PATH=<any local folder>, BACKEND_URL=http://127.0.0.1:8000,
#   LLM_PROVIDER, GEMINI_API_KEY or OLLAMA_*  (see advisor/env.snippet)
cd advisor ; pip install -r requirements.txt
python -m scripts.ingest
python -m uvicorn app.main:app --port 8003

# 4 demo (registers a demo user, uploads data, asks the advisor)
cd advisor ; python -m scripts.e2e_demo
```

## Endpoints
- `GET  /health` (no login)
- `POST /chat` with `Authorization: Bearer <access token>` and `{"message": "...", "stream": true|false}`.
  `stream=true` returns server-sent events `token`, `sources`, `done` (or `error`); `stream=false` returns JSON.
- Frontend: `frontend/src/pages/AdvisorChat.tsx` + `frontend/src/lib/advisorStream.ts` (needs `npm i react-markdown`, a route, and a `getAccessToken` in `lib/auth`).

## Known issues to fix when merging D's branch
- `advisor_tools.py` on D's branch needs the two-line fix in `_income_estimate` (SQLite returns naive datetimes):
  `if first.tzinfo is None: first = first.replace(tzinfo=timezone.utc)` before `(now - first).days`. Postgres is not affected.
- The 15 knowledge documents are unverified drafts (`verified: false`); the "as of" dates are draft dates.
- Time to first token and Docker build have not been measured/verified.