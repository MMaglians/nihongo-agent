# Router fine-tuning: evaluation plan (fixed 2026-12-08, before any prediction)

Models: Qwen3-0.6B base; Qwen3-0.6B + LoRA (r=16, alpha=32, all linear layers, 3 epochs);
Gemini (gemini-3.5-flash-lite, structured output with the Route schema, as in production).
Same prompt for all three: variant "politica" in finetune/router_prompt.py. Greedy / temperature 0.
Test set: finetune/dataset/router_test.jsonl, 58 messages (28 v1 + 30 extra), frozen.

Primary metric: route accuracy (invalid JSON counts as wrong), Wilson 95% CI, also on the
v1 and extra subsets and on the 3 v1 router failures.
Paired comparison: exact McNemar on the same 58 messages, LoRA vs Gemini and LoRA vs base
(ai-lab notebooks/eval_report.ipynb).
Secondary: valid-JSON rate (local models; Gemini is schema-constrained), median and p95 latency
(local models on a Colab T4, Gemini from my PC over the network: different hardware), tokens and
cost per 1,000 requests, training time and peak GPU memory.
Decision rule for using the LoRA router in the agent: valid JSON >= 57/58 AND accuracy not lower
than Gemini by more than 3 messages (n = 58 cannot detect small differences). Otherwise Gemini
stays, and the result is reported as it is.
Forgetting: 3 general prompts with and without the adapter, qualitative.