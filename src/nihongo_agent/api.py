"""Servizio HTTP del pilastro: GET /health senza autenticazione, POST /chat con token di accesso.

Avvio in locale:  uv run uvicorn --factory nihongo_agent.api:create_app --port 8000
Nel container:    python -m nihongo_agent.api   (host e porta da HOST e PORT, come vuole Render)
Il token arriva da get_secret("DEMO_ACCESS_TOKEN"): se manca, il servizio non parte (fail closed).
Ordine dei controlli su /chat: token -> rate limit -> lunghezza -> filtro injection -> agente.
"""
import hmac
import os
import threading
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.genai import errors
from pydantic import BaseModel, Field

from nihongo_agent.app_logging import log_content_enabled, setup_logging
from nihongo_agent.guardrails import RateLimiter, check_injection
from nihongo_agent.observe import new_request_id, request_scope
from nihongo_agent.secret_store import get_secret

load_dotenv()  # in locale DEMO_ACCESS_TOKEN e GEMINI_API_KEY arrivano dal .env

TOKEN_NAME = "DEMO_ACCESS_TOKEN"
DEFAULT_RATE_LIMIT = 10      # richieste al minuto per token
DEFAULT_MAX_CHARS = 1000     # caratteri per messaggio


def env_int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    return int(value) if value else default


class ChatIn(BaseModel):
    message: str = Field(min_length=1)
    thread_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


class ChatOut(BaseModel):
    reply: str
    thread_id: str
    request_id: str


class PillarAgent:
    """Il grafo v1 dietro un metodo turn(): lo stesso che usa la chat a riga di comando."""

    def __init__(self, graph, model: str):
        self.graph, self.model = graph, model

    def turn(self, thread_id: str, text: str) -> str:
        from nihongo_agent.graph import run_turn_v1
        config = {"configurable": {"thread_id": thread_id}}
        before = self.graph.get_state(config)
        try:
            return run_turn_v1(self.graph, thread_id, text)
        except errors.APIError:
            if before.values:  # scarta il turno rotto, come in chat_v1.py
                self.graph.update_state(before.config, None)
            raise


def build_agent(logger) -> PillarAgent:
    """Costruisce il vero agente (dizionario, Gemini, appunti, grafo). Non usato nei test."""
    from google import genai
    from langgraph.checkpoint.memory import InMemorySaver

    from nihongo_agent.config import get_api_key, get_embed_model_name, get_model_name
    from nihongo_agent.graph import build_graph
    from nihongo_agent.notes import gemini_embedder
    from nihongo_agent.notes_backend import make_notes_index
    from nihongo_agent.tools import get_dictionary
    from nihongo_agent.tracing import TraceLog

    get_dictionary()
    client = genai.Client(api_key=get_api_key())
    model, embed_model = get_model_name(), get_embed_model_name()
    notes, description = make_notes_index(gemini_embedder(client, embed_model), embed_model)
    trace = TraceLog(logger=logger, log_content=log_content_enabled(), keep_events=False)
    graph = build_graph(client, model, trace=trace, checkpointer=InMemorySaver(), notes=notes)
    logger.info("startup", extra={"fields": {"model": model, "notes": description}})
    return PillarAgent(graph, model)


def create_app(agent: PillarAgent | None = None, token: str | None = None, logger=None,
               rate_limit: int | None = None, max_chars: int | None = None, clock=None) -> FastAPI:
    logger = logger or setup_logging()
    token = token or get_secret(TOKEN_NAME)  # senza token il servizio non parte
    rate_limit = rate_limit or env_int("RATE_LIMIT_PER_MIN", DEFAULT_RATE_LIMIT)
    max_chars = max_chars or env_int("MAX_INPUT_CHARS", DEFAULT_MAX_CHARS)
    limiter = RateLimiter(rate_limit, clock=clock) if clock else RateLimiter(rate_limit)
    state = {"agent": agent}
    lock = threading.Lock()  # un turno alla volta: SQLite condiviso e poca CPU sul piano gratuito
    bearer = HTTPBearer(auto_error=False)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if state["agent"] is None:
            state["agent"] = build_agent(logger)  # /health risponde solo quando l'agente è pronto
        logger.info("limits", extra={"fields": {"rate_limit_per_min": rate_limit, "max_chars": max_chars}})
        yield

    app = FastAPI(title="nihongo-agent", version="0.4.0", lifespan=lifespan)

    def check_token(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
        given = credentials.credentials if credentials else ""
        if not hmac.compare_digest(given.encode(), token.encode()):  # confronto a tempo costante
            raise HTTPException(status_code=401, detail="token di accesso mancante o errato",
                                headers={"WWW-Authenticate": "Bearer"})
        return given

    def reject(status: int, event: str, detail: str, request_id: str, headers=None, **fields):
        """Rifiuta la richiesta lasciando un evento di log dedicato (mai il testo dell'utente)."""
        logger.warning(event, extra={"fields": {"request_id": request_id, **fields}})
        raise HTTPException(status_code=status, detail=f"{detail} (request_id={request_id})",
                            headers={"X-Request-ID": request_id, **(headers or {})})

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/docs")  # chi apre l'URL vede subito la documentazione interattiva

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/chat", response_model=ChatOut)
    def chat(body: ChatIn, response: Response, key: str = Depends(check_token)) -> ChatOut:
        request_id = new_request_id()
        wait = limiter.check(key)
        if wait:
            seconds = max(1, round(wait))
            reject(429, "rate_limited", f"troppe richieste: massimo {rate_limit} al minuto, "
                   f"riprova tra {seconds} s", request_id, {"Retry-After": str(seconds)}, retry_after=seconds)
        if len(body.message) > max_chars:
            reject(413, "input_too_long", f"messaggio troppo lungo: massimo {max_chars} caratteri",
                   request_id, chars=len(body.message), max_chars=max_chars)
        rule = check_injection(body.message)
        if rule:
            reject(400, "injection_blocked", "richiesta rifiutata dal filtro di sicurezza",
                   request_id, rule=rule)
        agent = state["agent"]
        thread_id = body.thread_id or str(uuid.uuid4())
        response.headers["X-Request-ID"] = request_id
        try:
            with lock, request_scope(logger, agent.model, request_id=request_id):
                reply = agent.turn(thread_id, body.message)
        except errors.APIError as exc:
            status = 503 if isinstance(exc, errors.ServerError) else 502
            raise HTTPException(status_code=status, headers={"X-Request-ID": request_id},
                                detail=f"errore del modello ({exc.code}); request_id={request_id}") from None
        return ChatOut(reply=reply, thread_id=thread_id, request_id=request_id)

    return app


def main() -> None:
    """Avvio nel container: Render passa la porta in PORT e vuole l'host 0.0.0.0."""
    import uvicorn
    uvicorn.run("nihongo_agent.api:create_app", factory=True,
                host=os.getenv("HOST", "127.0.0.1"), port=env_int("PORT", 8000))


if __name__ == "__main__":
    main()