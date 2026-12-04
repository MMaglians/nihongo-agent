"""Statistiche dai log JSON: latenza p50/p95, token medi, costo medio per richiesta.

Legge solo le righe con "msg": "request" (una per richiesta); le altre righe
JSON e le righe non JSON (output della chat, traceback) vengono contate e saltate.
"""
import json
from pathlib import Path

import numpy as np

MIN_RELIABLE_N = 20  # sotto questa soglia il p95 è quasi il massimo: lo diciamo nel report

def _parse_json_line(line: str) -> dict | None:
    """Legge una riga JSON, anche se preceduta da un prefisso (ora e istanza copiate dai log di Render)."""
    start = line.find("{")
    if start < 0:
        return None
    try:
        row = json.loads(line[start:])
    except json.JSONDecodeError:
        return None
    return row if isinstance(row, dict) else None

def load_requests(paths: list[Path]) -> tuple[list[dict], int]:
    rows, skipped = [], 0
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip().lstrip("\ufeff")  # PowerShell può aggiungere il BOM
            if not line:
                continue 
            row = _parse_json_line(line)
            if row is None:
                skipped += 1
                continue
            if row.get("msg") == "request":
                rows.append(row)
    return rows, skipped

def filter_since(rows: list[dict], since: str | None) -> list[dict]:
    """Tiene le richieste con "time" >= since (UTC, formato ISO: 2026-12-04T09:41:07)."""
    if not since:
        return rows
    return [r for r in rows if str(r.get("time", "")) >= since]


def summarize(rows: list[dict]) -> dict:
    if not rows:
        raise ValueError("nessuna riga 'request' nei log: hai lanciato con LOG_JSON=1?")
    ok = [r for r in rows if r.get("status") == "ok"]
    latency = np.array([r["latency_ms"] for r in ok], dtype=float)
    llm = np.array([r["llm_ms"] for r in ok], dtype=float)
    costs = [r["cost_usd"] for r in ok if r.get("cost_usd") is not None]
    tools = [t for r in rows for t in r.get("tools", [])]
    summary = {
        "requests": len(rows),
        "ok": len(ok),
        "errors": len(rows) - len(ok),
        "latency_p50_ms": float(np.percentile(latency, 50)) if len(ok) else None,
        "latency_p95_ms": float(np.percentile(latency, 95)) if len(ok) else None,
        "llm_p50_ms": float(np.percentile(llm, 50)) if len(ok) else None,
        "input_tokens_mean": float(np.mean([r["input_tokens"] for r in ok])) if ok else None,
        "output_tokens_mean": float(np.mean([r["output_tokens"] for r in ok])) if ok else None,
        "cost_mean_usd": float(np.mean(costs)) if costs else None,
        "cost_per_1000_usd": float(np.mean(costs) * 1000) if costs else None,
        "requests_without_price": len(ok) - len(costs),
        "tool_calls": len(tools),
        "tool_errors": sum(1 for t in tools if not t.get("ok")),
        "models": sorted({r.get("model") for r in rows if r.get("model")}),
    }
    summary["small_sample"] = len(ok) < MIN_RELIABLE_N
    return summary


def to_markdown(s: dict) -> str:
    def fmt(value, pattern):
        return "n/d" if value is None else pattern.format(value)

    lines = [
        "| Metrica | Valore |",
        "|---|---|",
        f"| Richieste (ok / errori) | {s['requests']} ({s['ok']} / {s['errors']}) |",
        f"| Latenza p50 / p95 | {fmt(s['latency_p50_ms'], '{:.0f}')} / {fmt(s['latency_p95_ms'], '{:.0f}')} ms |",
        f"| Latenza LLM p50 | {fmt(s['llm_p50_ms'], '{:.0f}')} ms |",
        f"| Token medi input / output | {fmt(s['input_tokens_mean'], '{:.0f}')} / {fmt(s['output_tokens_mean'], '{:.0f}')} |",
        f"| Costo medio per richiesta | {fmt(s['cost_mean_usd'], '{:.6f}')} $ |",
        f"| Costo per 1.000 richieste | {fmt(s['cost_per_1000_usd'], '{:.2f}')} $ |",
        f"| Chiamate ai tool (errori) | {s['tool_calls']} ({s['tool_errors']}) |",
        f"| Modelli | {', '.join(s['models']) or 'n/d'} |",
    ]
    if s["small_sample"]:
        lines.append(f"\nAttenzione: solo {s['ok']} richieste riuscite; con meno di {MIN_RELIABLE_N} il p95 "
                     "coincide quasi con il massimo e non è una stima affidabile.")
    if s["requests_without_price"]:
        lines.append(f"\n{s['requests_without_price']} richieste senza prezzo: modello assente da PRICES_PER_1M.")
    return "\n".join(lines)