"""Riassume i log JSON del pilastro: latenza p50/p95, token medi, costo medio per richiesta.

Uso:  uv run python scripts/summarize_logs.py logs/week9_run.jsonl [altri file...] [--since 2026-12-04T09:41:07] [--json]
"""
import argparse
import json
from pathlib import Path

from nihongo_agent.log_stats import filter_since, load_requests, summarize, to_markdown


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="+", type=Path, help="file .jsonl con i log (LOG_JSON=1)")
    parser.add_argument("--since", help="solo richieste dal momento indicato (UTC, per esempio 2026-12-04T09:41:07)")
    parser.add_argument("--json", action="store_true", help="stampa il riepilogo in JSON")
    args = parser.parse_args()
    rows, skipped = load_requests(args.paths)
    rows = filter_since(rows, args.since)
    summary = summarize(rows)
    summary["non_json_lines"] = skipped
    print(json.dumps(summary, indent=2) if args.json else to_markdown(summary))


if __name__ == "__main__":
    main()