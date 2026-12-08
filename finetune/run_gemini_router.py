"""Baseline API: il router Gemini sul test set, con lo stesso prompt dei modelli locali.

Uso:  uv run python finetune/run_gemini_router.py --prompt politica
Scrive finetune/results/preds_gemini_<prompt>.jsonl e riprende da dove si era fermato.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from google import genai
from google.genai import types

from nihongo_agent import router_data as rd
from nihongo_agent.config import get_api_key, get_model_name
from nihongo_agent.graph import Route
from nihongo_agent.retry import generate_with_retry

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "finetune"))
import router_prompt as rp  # noqa: E402  (file accanto a questo script)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", choices=sorted(rp.PROMPTS), default="politica")
    parser.add_argument("--pause", type=float, default=4.0, help="secondi tra due chiamate")
    args = parser.parse_args()

    test = rd.read_jsonl(ROOT / "finetune" / "dataset" / "router_test.jsonl")
    out = ROOT / "finetune" / "results" / f"preds_gemini_{args.prompt}.jsonl"
    out.parent.mkdir(exist_ok=True)
    preds = rd.read_jsonl(out) if out.exists() else []
    client = genai.Client(api_key=get_api_key())
    model = get_model_name()
    # stessa configurazione del router in produzione (graph.py): JSON con schema Route, temperatura 0
    config = types.GenerateContentConfig(response_mime_type="application/json", response_schema=Route, temperature=0)

    for row in test[len(preds):]:  # ripresa: salta le righe già fatte
        t0 = time.perf_counter()
        response = generate_with_retry(client, model=model, contents=rp.build_prompt(row, args.prompt), config=config)
        ms = (time.perf_counter() - t0) * 1000
        route, valid = rp.parse_route(response.text or "")
        meta = response.usage_metadata
        pred = {"model": f"gemini:{model}", "message": row["message"], "source": row["source"],
                "category": row["category"], "gold": row["route"], "pred": route, "valid": valid,
                "raw": response.text, "latency_ms": round(ms, 1),
                "in_tokens": meta.prompt_token_count if meta else None,
                "out_tokens": meta.candidates_token_count if meta else None,
                "thinking_tokens": meta.thoughts_token_count if meta else None}
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(pred, ensure_ascii=False) + "\n")
        preds.append(pred)
        print(f"{len(preds):2d}/{len(test)} {row['route']:9s} -> {route}")
        time.sleep(args.pause)

    ok = sum(p["pred"] == p["gold"] for p in preds)
    lat = sorted(p["latency_ms"] for p in preds)
    print(f"Accuratezza {ok}/{len(preds)} | JSON validi {sum(p['valid'] for p in preds)} | "
          f"latenza mediana {lat[len(lat) // 2]:.0f} ms | file {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()