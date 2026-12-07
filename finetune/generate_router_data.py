"""Genera messaggi sintetici per il router con Gemini. Riprende da dove si era fermato.

Uso:  uv run python finetune/generate_router_data.py [--batch 20] [--pause 6]
Scrive data/router_raw.jsonl (cartella ignorata da Git).
"""
import argparse
import json
import random
import time
from collections import Counter
from pathlib import Path

from google import genai

from nihongo_agent import router_data as rd
from nihongo_agent.config import get_api_key, get_model_name
from nihongo_agent.dictionary import Dictionary

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "router_raw.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", type=int, default=20)
    parser.add_argument("--pause", type=float, default=6.0, help="secondi tra due chiamate")
    parser.add_argument("--seed", type=int, default=10)
    args = parser.parse_args()

    dictionary = Dictionary.from_file(seed=args.seed)
    test = rd.load_test_set(ROOT / "eval" / "questions_v1.txt", ROOT / "finetune" / "test_extra.txt", dictionary)
    forbidden = rd.forbidden_terms(test, dictionary)
    done = Counter(row["category"] for row in rd.read_jsonl(RAW)) if RAW.exists() else Counter()
    client = genai.Client(api_key=get_api_key())
    model = get_model_name()
    RAW.parent.mkdir(exist_ok=True)

    for name, cat in rd.CATEGORIES.items():
        rng = random.Random(f"{args.seed}-{name}-{done[name]}")  # seme diverso a ogni ripresa
        while done[name] < cat.n:
            n = min(args.batch, cat.n - done[name])
            style = rd.STYLES[(done[name] // args.batch) % len(rd.STYLES)]
            words = rd.sample_words(dictionary, cat.words, n, forbidden, rng) if cat.words else []
            messages = rd.generate_batch(client, model, rd.generation_prompt(name, n, style, words))
            with RAW.open("a", encoding="utf-8") as f:
                for m in messages:
                    row = {"message": m, "category": name, "route": cat.route, "style": style, "model": model}
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            done[name] += len(messages)
            print(f"{name:24s} {done[name]:3d}/{cat.n}")
            time.sleep(args.pause)
    print(f"Fatto: {sum(done.values())} messaggi in {RAW.relative_to(ROOT)}")


if __name__ == "__main__":
    main()