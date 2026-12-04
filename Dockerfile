# Sceglie immagine di base -> Immagine del pilastro: Python 3.12 + dipendenze bloccate in uv.lock. Nessun segreto né appunto dentro.
FROM python:3.12-slim-trixie

# COPY: copia file dal build context o da un'altra immagine
# uv preso dalla sua immagine ufficiale, versione fissata (stessa famiglia di uv_build nel pyproject)
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/

#ENV: imposta variabili
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_PYTHON_DOWNLOADS=0 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# RUN: esegue un comando durante la build dell'immagine (ogni RUN crea uno strato)
# 1) Solo le dipendenze: questo strato si ricostruisce solo se cambiano pyproject.toml o uv.lock
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project

# 2) Dizionario JMdict: versione fissata, impronta SHA-256 controllata, ridotto ai campi usati
#    (circa 240 MB di RAM invece di 390: il piano gratuito di Render ha 512 MB). Strato in cache
#    finché non cambia lo script. In Compose il volume ./data lo copre con il dizionario del PC.
COPY scripts/fetch_jmdict.py /app/scripts/fetch_jmdict.py
RUN python scripts/fetch_jmdict.py --pinned --slim

# 3) Il codice del progetto (il .dockerignore tiene fuori .env, appunti privati e dati)
COPY . /app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked

# 4) Utente senza privilegi: se qualcosa va storto, dentro il container non è root
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/data /app/logs \
    && chown app /app/data /app/logs
USER app
# -> il container gira come utente senza privilegi (pratica standard di sicurezza)
ENV PATH="/app/.venv/bin:$PATH" \
    HOST=0.0.0.0 \
    PORT=8000
# HOST=0.0.0.0: nel container il servizio deve accettare connessioni da fuori (Render lo richiede).
# PORT: Render la sovrascrive (default 10000). Sul PC: docker run -p 8000:8000
#CMD: comando predefinito all'avvio del container -> il servizio HTTP (la chat CLI la avvia il compose)
CMD ["python", "-m", "nihongo_agent.api"]