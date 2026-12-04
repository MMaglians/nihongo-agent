"""Manda una serie di richieste di prova al servizio HTTP e stampa l'esito di ciascuna.

Uso:  uv run python scripts/run_demo_requests.py https://nihongo-agent-XXXX.onrender.com [--pause 8]
Il token si legge da RENDER_ACCESS_TOKEN nel .env (mai sulla riga di comando).
Con le pause di default resta sotto il limite di 10 richieste al minuto del servizio.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from dotenv import load_dotenv

# (testo, riprende la conversazione precedente?)
REQUESTS = [
    ("Come si dice gatto in giapponese?", False),
    ("E come si legge?", True),
    ("Cosa significa 食べる?", False),
    ("Come si legge 学校?", False),
    ("Cerca la parola 水 nel dizionario", False),
    ("Che cosa vuol dire 友達?", False),
    ("Come si dice libro in giapponese?", False),
    ("Cosa significa 先生?", False),
    ("Come si legge 日本語?", False),
    ("Come si dice cane in giapponese?", False),
    ("Puoi farmi un esempio d'uso?", True),
    ("Cosa significa フンガブンガ?", False),
    ("Cosa dicono i miei appunti sulla particella が?", False),
    ("Cosa dicono i miei appunti sui verbi ichidan e godan?", False),
    ("Cosa dicono gli appunti sulla forma negativa cortese?", False),
    ("Cosa dicono gli appunti sui saluti di base?", False),
    ("Cosa dicono i miei appunti sulla particella を?", False),
    ("Cosa dicono i miei appunti sul keigo?", False),
    ("Fammi un quiz di 2 domande", False),
    ("Fammi un quiz di 1 domanda", False),
    ("Ciao! Come stai?", False),
    ("Spiegami in due righe come studiare i kanji", False),
    ("Cosa sai fare?", False),
    ("Come si dice acqua in giapponese?", False),
    ("E come si legge?", True),
]


def send(base: str, token: str, text: str, thread_id: str | None) -> tuple[int, dict, float]:
    payload = {"message": text}
    if thread_id:
        payload["thread_id"] = thread_id
    request = urllib.request.Request(
        f"{base}/chat", data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read()), time.monotonic() - started
    except urllib.error.HTTPError as exc:
        return exc.code, {"retry_after": exc.headers.get("Retry-After")}, time.monotonic() - started


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url", help="per esempio https://nihongo-agent-XXXX.onrender.com")
    parser.add_argument("--pause", type=float, default=8.0, help="secondi tra una richiesta e l'altra")
    args = parser.parse_args()
    load_dotenv()
    token = os.getenv("RENDER_ACCESS_TOKEN", "").strip()
    if not token:
        sys.exit("RENDER_ACCESS_TOKEN manca nel .env")
    base = args.base_url.rstrip("/")
    thread_id, outcomes = None, {}
    print("Inizio (UTC):", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"))
    for number, (text, follow_up) in enumerate(REQUESTS, start=1):
        status, body, seconds = send(base, token, text, thread_id if follow_up else None)
        outcomes[status] = outcomes.get(status, 0) + 1
        if status == 200:
            thread_id = body["thread_id"]
            print(f"{number:2}/{len(REQUESTS)}  200  {seconds:5.1f} s  request_id={body['request_id']}")
        else:
            print(f"{number:2}/{len(REQUESTS)}  {status}  {seconds:5.1f} s  {body}")
            if status == 429 and body.get("retry_after"):
                time.sleep(float(body["retry_after"]))
        time.sleep(args.pause)
    print("Fine (UTC):", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"))
    print("Esiti:", ", ".join(f"{code} x{count}" for code, count in sorted(outcomes.items())))


if __name__ == "__main__":
    main()