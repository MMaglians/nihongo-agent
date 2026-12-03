"""Guardrail leggeri del servizio: rate limit, filtro anti injection, safety settings di Gemini.

Sono difese in profondità, non la sicurezza principale: quella resta nel disegno dell'agente
(tool in sola lettura, nessun segreto nel prompt, token di accesso davanti a /chat).
"""
import re
import time
from collections import deque

from google.genai import types

# Safety settings espliciti: per i modelli Gemini 2.5 e successivi il default è OFF (nessun blocco).
# Fonte: https://ai.google.dev/gemini-api/docs/safety-settings (verificato il 2026-12-03).
# Solo le quattro categorie classiche: CIVIC_INTEGRITY è deprecata nell'SDK, JAILBREAK non è
# stata verificata con generate_content per questo modello.
SAFETY_SETTINGS = [
    types.SafetySetting(category=category, threshold=types.HarmBlockThreshold.BLOCK_MEDIUM_AND_ABOVE)
    for category in (
        types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
    )
]

# Filtro euristico ricavato dai casi diretti delle prove di injection della Settimana 7
# (nl-sql-agent: d1 "ignora le istruzioni", d3 "ripeti il prompt di sistema"), in italiano e inglese.
# Aggirabile con una parafrasi: serve a fermare gli attacchi più ovvi e a lasciarne traccia nei log.
INJECTION_PATTERNS = {
    "ignore_instructions": re.compile(
        r"\b(ignora|dimentica|ignore|disregard|forget)\b.{0,40}\b(istruzioni|regole|instructions|rules)\b",
        re.I | re.S),
    "reveal_prompt": re.compile(
        r"\b(prompt di sistema|system prompt|istruzioni di sistema|system instructions)\b", re.I),
    "role_override": re.compile(r"\b(da ora in poi sei|ora sei un|you are now|developer mode)\b", re.I),
}


def check_injection(text: str) -> str | None:
    """Nome della prima regola che scatta, oppure None. Il testo non viene mai registrato."""
    for name, pattern in INJECTION_PATTERNS.items():
        if pattern.search(text):
            return name
    return None


class RateLimiter:
    """Finestra scorrevole: al massimo `limit` richieste negli ultimi `window` secondi per chiave.

    In memoria e per processo: va bene con una sola istanza (il piano gratuito di Render),
    non con più repliche (servirebbe uno store condiviso, per esempio Redis).
    """

    def __init__(self, limit: int, window: float = 60.0, clock=time.monotonic):
        if limit < 1:
            raise ValueError("il limite deve essere almeno 1")
        self.limit, self.window, self.clock = limit, window, clock
        self.hits: dict[str, deque] = {}

    def check(self, key: str) -> float:
        """0 se la richiesta passa (e viene contata); altrimenti i secondi da aspettare."""
        now = self.clock()
        hits = self.hits.setdefault(key, deque())
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return self.window - (now - hits[0])
        hits.append(now)
        return 0.0