"""Osservabilità minima: per ogni richiesta un request_id e una riga di riepilogo nei log.

Il request_id vive in una ContextVar: ogni evento registrato durante la richiesta
(chiamate al modello, tool, errori) lo riceve senza passarlo a mano da una funzione all'altra.
"""
import contextvars
import logging
import time
import uuid
from contextlib import contextmanager

# Listino Gemini API, tier a pagamento "Standard", USD per 1 milione di token.
# Fonte: https://ai.google.dev/pricing, verificato il 2026-11-30.
# Con il tier gratuito la spesa reale è 0: questo è il costo che si pagherebbe col tier a pagamento.
# I token di thinking si pagano come output. Gli embedding delle domande (retrieve) non sono contati.
PRICES_PER_1M = {
    "gemini-3.5-flash-lite": {"input": 0.30, "output": 2.50},
}

_current: contextvars.ContextVar["RequestStats | None"] = contextvars.ContextVar(
    "nihongo_request", default=None)


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Costo stimato in USD; None se il modello non è nel listino (meglio nessun numero che uno falso)."""
    price = PRICES_PER_1M.get(model)
    if price is None:
        return None
    return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000


class RequestStats:
    """Accumula ciò che succede in una richiesta: chiamate al modello, token, tool, rotta."""

    def __init__(self, request_id: str):
        self.request_id = request_id
        self.llm_calls = 0
        self.llm_ms = 0.0
        self.input_tokens = 0
        self.output_tokens = 0   # output + thinking: si pagano allo stesso prezzo
        self.tools: list[dict] = []
        self.route: str | None = None

    def record(self, kind: str, data: dict) -> None:
        if kind == "model":
            self.llm_calls += 1
            self.llm_ms += float(data.get("seconds") or 0) * 1000
            self.input_tokens += data.get("input_tokens") or 0
            self.output_tokens += (data.get("output_tokens") or 0) + (data.get("thinking_tokens") or 0)
        elif kind == "tool":
            result = data.get("result")
            ok = not (isinstance(result, dict) and "error" in result)
            self.tools.append({"name": data.get("name"), "ok": ok})
        elif kind == "route":
            self.route = data.get("route")

    def summary(self, model: str | None, latency_ms: float, status: str) -> dict:
        cost = estimate_cost(model, self.input_tokens, self.output_tokens) if model else None
        return {
            "request_id": self.request_id,
            "status": status,
            "latency_ms": round(latency_ms),
            "llm_ms": round(self.llm_ms),
            "llm_calls": self.llm_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": None if cost is None else round(cost, 8),
            "model": model,
            "route": self.route,
            "tools": self.tools,
        }


def current_request_id() -> str | None:
    stats = _current.get()
    return stats.request_id if stats else None


def record(kind: str, data: dict) -> None:
    """Chiamata da TraceLog per ogni evento: fuori da una richiesta non fa nulla."""
    stats = _current.get()
    if stats is not None:
        stats.record(kind, data)


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]


@contextmanager
def request_scope(logger: logging.Logger | None = None, model: str | None = None,
                  request_id: str | None = None, clock=time.perf_counter):
    """Apre una richiesta; all'uscita scrive la riga 'request' (anche se la richiesta fallisce)."""
    stats = RequestStats(request_id or new_request_id())
    token = _current.set(stats)
    started = clock()
    status, error, code = "ok", None, None
    try:
        yield stats
    except Exception as exc:
        status, error, code = "error", type(exc).__name__, getattr(exc, "code", None)
        raise
    finally:
        fields = stats.summary(model, (clock() - started) * 1000, status)
        if error:
            fields["error"] = error
            fields["error_code"] = code  # es. 404 modello inesistente, 429 quota, 503 server
        if logger is not None:
            level = logging.ERROR if status == "error" else logging.INFO
            logger.log(level, "request", extra={"fields": fields})
        _current.reset(token)