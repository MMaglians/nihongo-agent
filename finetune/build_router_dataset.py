"""Dal grezzo al dataset pubblico: pulizia, deduplica, contaminazione, split.

Uso:  uv run python finetune/build_router_dataset.py [--show 5]
Legge data/router_raw.jsonl e scrive finetune/dataset/ (train, val, test, report).
"""
import argparse
import json
import random
from collections import Counter
from pathlib import Path

from nihongo_agent import router_data as rd
from nihongo_agent.dictionary import Dictionary

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "router_raw.jsonl"
OUT = ROOT / "finetune" / "dataset"   # NON "data/": quella cartella è ignorata da Git


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", type=int, default=0, help="esempi a caso per categoria da controllare")
    parser.add_argument("--seed", type=int, default=10)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    dictionary = Dictionary.from_file(seed=args.seed)

    test = rd.load_test_set(ROOT / "eval" / "questions_v1.txt", ROOT / "finetune" / "test_extra.txt", dictionary)
    forbidden = rd.forbidden_terms(test, dictionary)
    test_grams = [(t["message"], rd.trigrams(t["message"])) for t in test]

    raw = rd.read_jsonl(RAW)
    rows = [{"message": r["message"].strip(), "category": r["category"], "route": r["route"], "source": "synthetic"}
            for r in raw if 2 <= len(r["message"].strip()) <= 300]
    too_long_or_short = len(raw) - len(rows)

    rows, duplicates = rd.dedup(rows)
    clean, reasons = [], Counter()
    for row in rows:
        reason = rd.contamination_reason(row["message"], test_grams, forbidden)
        if reason:
            reasons[reason.split(":")[0]] += 1
        else:
            clean.append(row)
    for row in clean:
        row["previous"] = rd.build_previous(row["category"], rng, dictionary)

    train, val = rd.split_stratified(clean, seed=args.seed)
    rd.write_jsonl(OUT / "router_train.jsonl", train)
    rd.write_jsonl(OUT / "router_val.jsonl", val)
    rd.write_jsonl(OUT / "router_test.jsonl", test)

    report = {
        "raw": len(raw), "too_long_or_short": too_long_or_short, "duplicates": len(duplicates),
        "contaminated": dict(reasons), "train": len(train), "val": len(val), "test": len(test),
        "train_routes": dict(Counter(r["route"] for r in train)),
        "test_routes": dict(Counter(r["route"] for r in test)),
        "train_categories": dict(Counter(r["category"] for r in train)),
    }
    (OUT / "build_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))

    # i 5 messaggi senza giapponese più vicini al test: da guardare a occhio
    closest = sorted(((max(max(rd.jaccard(rd.trigrams(r["message"]), g), rd.containment(rd.trigrams(r["message"]), g))
                           for _, g in test_grams), r["message"])
                      for r in train if not rd.jp_runs(r["message"])), reverse=True)[:5]
    print("\nPiù vicini al test, senza giapponese (max di Jaccard e contenimento, messaggio):")
    for score, message in closest:
        print(f"  {score:.2f}  {message}")

    if args.show:
        for cat in rd.CATEGORIES:
            group = [r for r in train if r["category"] == cat]
            print(f"\n== {cat} -> {rd.CATEGORIES[cat].route}")
            for r in rng.sample(group, min(args.show, len(group))):
                print("  ", r["message"].replace("\n", " "))


if __name__ == "__main__":
    main()