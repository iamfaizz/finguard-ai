import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import StreamingResponse

from app.auth import AuthedUser, get_current_user
from app.config import settings
from app.llm_client import get_llm
from app.orchestrator import Advisor
from app.rate_limit import RateLimiter
from app.retriever import Retriever
from app.tools import BackendTools
from shared.contracts.advisor import (
    ChatError, ChatRequest, ChatResponse, DoneEvent, ErrorEvent, Health, Source, SourcesEvent, TokenEvent,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")  # make sure advisor logs are visible
log = logging.getLogger("advisor")
retriever = Retriever()
rate_limiter = RateLimiter(settings.rate_limit_per_min)
advisor = Advisor(retriever=retriever, llm_factory=get_llm, tools_factory=lambda token: BackendTools(token))


def llm_configured() -> bool:
    """Cheap check (no API call): Ollama needs no key; Gemini/Claude need their API key."""
    if settings.llm_provider == "gemini":
        return bool(settings.gemini_api_key)
    if settings.llm_provider == "claude":
        return bool(settings.anthropic_api_key)
    return True


def llm_key_env() -> str:
    """Name of the env var the selected provider needs (for clear error messages)."""
    return "GEMINI_API_KEY" if settings.llm_provider == "gemini" else "ANTHROPIC_API_KEY"


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not llm_configured():
        log.error("LLM_PROVIDER=%s but %s is empty: /chat will return 503 until it is set. "
                  "Set the key, or set LLM_PROVIDER=ollama.", settings.llm_provider, llm_key_env())
    try:
        await asyncio.to_thread(retriever.warm)
    except Exception:  # noqa: BLE001 - service must still start; /chat will report errors
        log.exception("retriever warm-up failed")
    yield


API_DESCRIPTION = (
    "Educational finance advisor. Answers from a small knowledge base plus the signed-in user's own VERIFIED numbers "
    "(fetched from the backend with the user's own token). Not licensed financial advice.\n\n"
    "Authentication: `POST /chat` needs `Authorization: Bearer <access token>` issued by the backend. Refresh tokens are rejected.\n\n"
    "Streaming (`stream=true`, the default) returns `text/event-stream`; see the `x-sse-events` extension of `POST /chat`."
)
app = FastAPI(title="FinGuard Advisor", version="1.0", description=API_DESCRIPTION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["POST", "GET"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/health", response_model=Health, summary="Liveness and LLM configuration")
def health() -> dict:
    return {"status": "ok", "provider": settings.llm_provider, "llm_configured": llm_configured()}


def _sse(event: dict) -> str:
    payload = {k: v for k, v in event.items() if k != "type"}
    return f"event: {event['type']}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _event_stream(req: ChatRequest, user: AuthedUser) -> AsyncIterator[str]:
    try:
        async for ev in advisor.run(req.message, req.history, user):
            yield _sse(ev)
    except Exception:  # noqa: BLE001 - never leak internals to the client
        log.exception("chat failed")
        msg = ("The advisor is not configured on the server yet." if not llm_configured()
               else "The advisor is temporarily unavailable. Please try again.")
        yield _sse({"type": "error", "message": msg})


SSE_EXAMPLE = (
    'event: token\ndata: {"text": "A SIP is "}\n\n'
    'event: token\ndata: {"text": "a fixed monthly investment [1]."}\n\n'
    'event: sources\ndata: {"sources": [{"index": 1, "title": "SIP and mutual fund basics", "source_url": "https://investor.sebi.gov.in/", '
    '"section": "What a SIP is", "as_of": "2026-11-25", "snippet": "..."}]}\n\n'
    'event: done\ndata: {"refused": false, "used_tools": [], "reason": null}\n\n'
)
CHAT_RESPONSES = {
    200: {
        "description": "stream=false: a JSON ChatResponse. stream=true: a text/event-stream (events: token, sources, done, or error).",
        "content": {"text/event-stream": {"schema": {"type": "string"}, "example": SSE_EXAMPLE}},
    },
    401: {"model": ChatError, "description": "Missing, invalid, expired or non-access (e.g. refresh) bearer token."},
    422: {"description": "Invalid body: message empty or over 500 characters, history over 6 items, bad role, or content over 1500 characters."},
    429: {"model": ChatError, "description": "Per-user rate limit exceeded (10 requests per minute). Retry-After header is set."},
    503: {"model": ChatError, "description": "The LLM provider is not configured, or the advisor is temporarily unavailable. Returned before any streaming starts."},
}
SSE_EVENTS = {
    "token": {"$ref": "#/components/schemas/TokenEvent"},
    "sources": {"$ref": "#/components/schemas/SourcesEvent"},
    "done": {"$ref": "#/components/schemas/DoneEvent"},
    "error": {"$ref": "#/components/schemas/ErrorEvent"},
}


@app.post(
    "/chat",
    response_model=ChatResponse,
    responses=CHAT_RESPONSES,
    summary="Ask the advisor",
    description="Requires a Bearer access token. Send `{message, history?, stream?}`. `history` is optional (max 6 turns); "
                "`stream` defaults to true. With stream=true the reply is a server-sent event stream: zero or more `token` events, "
                "then `sources`, then `done`; a failure mid-stream sends one `error` event instead.",
    openapi_extra={"security": [{"BearerAuth": []}], "x-sse-events": SSE_EVENTS},
)
async def chat(req: ChatRequest, user: AuthedUser = Depends(get_current_user)):
    # Check BEFORE the streaming branch: a misconfigured server must answer 503 in both modes,
    # not a 200 event-stream that only carries an error event.
    if not llm_configured():
        raise HTTPException(status_code=503, detail="Advisor LLM is not configured")
    if not rate_limiter.check(user.user_id):
        raise HTTPException(status_code=429, detail="Too many requests", headers={"Retry-After": "30"})
    if req.stream:
        return StreamingResponse(
            _event_stream(req, user),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    answer: list[str] = []
    sources: list[dict] = []
    used: list[str] = []
    refused = False
    try:
        async for ev in advisor.run(req.message, req.history, user):
            if ev["type"] == "token":
                answer.append(ev["text"])
            elif ev["type"] == "sources":
                sources = ev["sources"]
            elif ev["type"] == "done":
                used, refused = ev["used_tools"], ev["refused"]
    except Exception:  # noqa: BLE001
        log.exception("chat failed")
        detail = "Advisor LLM is not configured" if not llm_configured() else "Advisor temporarily unavailable"
        raise HTTPException(status_code=503, detail=detail) from None
    return ChatResponse(answer="".join(answer), sources=[Source(**s) for s in sources],
                        used_tools=used, refused=refused)


def custom_openapi() -> dict:
    """Adds what FastAPI cannot infer: the bearer scheme and the SSE event payload schemas."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    comps = schema.setdefault("components", {})
    comps.setdefault("securitySchemes", {})["BearerAuth"] = {
        "type": "http", "scheme": "bearer", "bearerFormat": "JWT",
        "description": "Access token from the backend login (/auth/login). Refresh tokens are rejected.",
    }
    schemas = comps.setdefault("schemas", {})
    for model in (TokenEvent, SourcesEvent, DoneEvent, ErrorEvent):
        sub = model.model_json_schema(ref_template="#/components/schemas/{model}")
        schemas.update(sub.pop("$defs", {}))
        schemas[model.__name__] = sub

    # Header(...) in the runtime auth dependency is an implementation detail.
    # Publish the JWT bearer security scheme as the single source of truth.
    chat_operation = schema.get("paths", {}).get("/chat", {}).get("post", {})
    parameters = chat_operation.get("parameters", [])
    chat_operation["parameters"] = [
        parameter for parameter in parameters
        if not (
            parameter.get("in") == "header"
            and parameter.get("name", "").lower() == "authorization"
        )
    ]
    if not chat_operation["parameters"]:
        chat_operation.pop("parameters", None)

    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi