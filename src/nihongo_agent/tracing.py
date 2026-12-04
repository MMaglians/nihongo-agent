"""Log delle tracce: una riga JSON per evento, in un file .jsonl e, se richiesto, nei log."""
import json
import logging
from datetime import datetime
from pathlib import Path

from nihongo_agent import observe
from nihongo_agent.app_logging import minimize

LEVELS = {"error": logging.ERROR, "limit": logging.WARNING}  # tutti gli altri eventi: INFO


class TraceLog:
    def __init__(self, path: Path | None = None, echo: bool = False,
                 logger: logging.Logger | None = None, log_content: bool = False,
                 keep_events: bool = True):
        self.path = path
        self.echo = echo
        self.logger = logger            # se c'è, ogni evento diventa anche una riga di log
        self.log_content = log_content  # False: nei log solo la lunghezza dei testi
        self.keep_events = keep_events  # False nel servizio: la lista crescerebbe all'infinito
        self.events: list[dict] = []  # copia in memoria, la usa la valutazione
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)

    def event(self, kind: str, **data) -> None:
        record = {"time": datetime.now().isoformat(timespec="seconds"), "kind": kind, **data}
        request_id = observe.current_request_id()
        if request_id:
            record["request_id"] = request_id
        observe.record(kind, data)  # alimenta il riepilogo della richiesta in corso
        if self.keep_events:
            self.events.append(record)
        if self.path is not None:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        if self.logger is not None:
            fields = {"kind": kind, **minimize(data, self.log_content)}
            self.logger.log(LEVELS.get(kind, logging.INFO), kind, extra={"fields": fields})
        if self.echo and kind in ("tool", "limit", "error"):
            detail = {k: v for k, v in data.items() if k != "step"}
            print(f"  [{kind}] {json.dumps(detail, ensure_ascii=False)[:300]}")