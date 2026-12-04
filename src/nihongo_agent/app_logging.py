"""Log per i container: una riga JSON per evento sullo standard error.

Nel container il file system è usa e getta: la piattaforma (Docker, Container Apps,
qualsiasi PaaS) raccoglie solo ciò che il processo scrive su stdout e stderr.
Due difese: i contenuti (testo dell'utente, argomenti e risultati dei tool) si
riducono alla lunghezza, salvo LOG_CONTENT=1; i valori dei segreti si mascherano.
"""
import json
import logging
import os
import sys
from datetime import datetime, timezone

from nihongo_agent.observe import current_request_id

CONTENT_KEYS = ("text", "args", "result")        # campi che possono contenere dati personali
SECRET_ENV = ("GEMINI_API_KEY", "COSMOS_KEY", "DEMO_ACCESS_TOKEN")    # variabili il cui valore non deve mai finire nei log
LOGGER_NAME = "nihongo"


def redact(line: str, env=None) -> str:
    """Sostituisce il valore di ogni segreto presente nell'ambiente con [REDACTED]."""
    env = os.environ if env is None else env
    for name in SECRET_ENV:
        value = env.get(name, "")
        if len(value) >= 8:  # niente sostituzioni su valori vuoti o troppo corti
            line = line.replace(value, "[REDACTED]")
    return line


def minimize(fields: dict, log_content: bool) -> dict:
    """Minimizzazione dei dati: dei contenuti resta solo la lunghezza in caratteri."""
    if log_content:
        return dict(fields)
    out = {}
    for key, value in fields.items():
        if key in CONTENT_KEYS:
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
            out[key] = {"chars": len(text)}
        else:
            out[key] = value
    return out


class JsonFormatter(logging.Formatter):
    """Trasforma un record di logging in una riga JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="seconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        request_id = current_request_id()
        if request_id:
            payload["request_id"] = request_id  # ogni riga della stessa richiesta ha lo stesso id
        payload.update(getattr(record, "fields", {}))
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return redact(json.dumps(payload, ensure_ascii=False, default=str))


def setup_logging(level: str | None = None, stream=None) -> logging.Logger:
    """Configura il logger 'nihongo': JSON su stderr, livello da LOG_LEVEL (default INFO)."""
    level = (level or os.getenv("LOG_LEVEL", "INFO")).strip().upper()
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger(LOGGER_NAME)
    logger.handlers[:] = [handler]   # chiamarla due volte non duplica le righe
    logger.setLevel(level)
    logger.propagate = False
    return logger


def json_logs_enabled() -> bool:
    return os.getenv("LOG_JSON", "0").strip() == "1"


def log_content_enabled() -> bool:
    return os.getenv("LOG_CONTENT", "0").strip() == "1"