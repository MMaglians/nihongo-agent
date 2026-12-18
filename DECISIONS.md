# Architecture decisions

## 1. Hand-written loop, no framework
Decision: the agent loop is ~80 lines of plain Python. Why: to understand and control every
step (history, tool execution, stop conditions). A graph framework comes in v1.

## 2. Manual function calling
Decision: `generate_content` with automatic function calling disabled. Why: the loop, the
traces and the step limit are explicit; the model requests, the code executes.

## 3. Model: gemini-3.5-flash-lite, set in .env
Decision: a Flash-Lite model. Why: it is the lightweight option and it has a free tier (Google
pricing page, 2026-10-30), which fits the zero-budget constraint. The exact free-tier quotas are per project, change often and are shown in Google AI Studio, so they are not hard-coded anywhere in the repository. Consequence: model names are deprecated and replaced regularly, so the model is configurable through `.env`.

## 4. Step limit of 6 per turn
Decision: max 6 model calls per user message. Why: it protects quota and cost from loops. A
typical question needs a tool call and a final answer (2-3 model calls), so 6 leaves a margin;
the evaluation reports the measured mean. The ReAct paper (Yao et al., 2023, section 3.2) also
caps steps in its question-answering experiments (7 for HotpotQA, 5 for FEVER), because more
steps did not improve performance. The number 6 here is my own choice, not derived from the paper.

## 5. Errors as observations, infrastructure errors retried
Decision: a failing tool returns an error object to the model; 5xx API errors are retried
with exponential backoff; 4xx (e.g. quota) are not. Why: the model can recover from a tool
error, but cannot fix a server outage.

## 6. JMdict common-only, downloaded on demand
Decision: the dictionary is not committed. Why: licence CC BY-SA 4.0 with attribution, and
the file changes weekly. Consequence: a fetch script and an acknowledgements section.

## 7. History in memory only
Decision: no persistence in v0. Why: persistent memory is the subject of v1.

## 8. Small hand-labelled evaluation first
Decision: 20 questions, Wilson intervals, criteria and targets written before the run.
Limits: one labeller, single run, single-turn. Next: bootstrap and paired tests (week 7).

## 9. LangGraph for v1, the v0 loop kept as baseline
Decision: v1 is a LangGraph state graph (router, tool loop, retrieval); `agent.py` and the v0
tool declarations are unchanged. Why: explicit control flow, per-thread checkpoints, and an
honest paired comparison with v0 on the same questions.

## 10. A router with structured output
Decision: one extra model call classifies each message (use tools / retrieve / answer) with a
Pydantic schema; on invalid output it falls back to the tool branch. It also sees the last
tutor message (max 300 characters), so a bare "B" is read as a quiz answer.
Cost: one more call per turn (see the evaluation).

## 11. Retrieved notes are sent, not stored
Decision: retrieved chunks enter the context window only for the current turn and are never
written to the conversation history. Why: the history does not fill up with repeated chunks.

## 12. RAG with Gemini embeddings and numpy
Decision: gemini-embedding-001 at 768 dimensions, normalised vectors, cosine similarity with
numpy, top 4; chunks split by Markdown headings (max 1000 characters); a SHA-256 fingerprint
rebuilds the index only when notes or model change. Why: a few hundred chunks do not need FAISS.

## 13. Handwritten notes: transcribe once, review by hand, index only reviewed pages
Decision: Goodnotes PDF split into 5-page blocks, transcribed by Gemini with structured output
(Markdown + list of doubts), never auto-corrected; only pages I reviewed are indexed.
Why: a misread word would become a "fact" of my notes. Notes, PDFs and transcripts are private
and never committed. Course material (Marugoto) is used only as a personal reference, not indexed:
its terms allow personal use only.

## 14. Progress memory in SQLite, quiz checked by code
Decision: quiz questions are stored as pending; `check_answer` compares the letter with the
stored one and records the result; words wrong more often than right are offered for review.
Why: the model no longer decides whether an answer is correct; progress survives sessions.
LangGraph's in-memory store would be lost on exit.

## 15. Private evaluation results, public redacted copy
Decision: full v1 results stay in `data/` (ignored); `eval/results_v1.json` replaces answers to notes questions with a placeholder.


## 16. An LLM judge validated against my labels before any use
Decision: the judge applies the same rules I used for hand labelling, gives a binary verdict with the reasoning first, sees only the evidence the agent had, and the answer under review is fenced and marked as text to evaluate, not instructions. It runs on a different model from the generator. Unreadable verdicts are kept as missing, not counted as wrong.
Why: a judge is a measuring instrument with known biases (position, length, self-preference) and must be calibrated on labels it has not seen. Agreement is reported with Cohen's kappa and its interval, and with the direction of the disagreements, because a judge that is more lenient than the human is the dangerous case.

## 17. Azure services through local emulators, no cloud account
Decision: Blob Storage and Cosmos DB run as the official Microsoft emulators in Docker; no Azure
subscription was created. Why: the free account needs a credit card and identity data that I chose
not to provide, the Learn sandbox is no longer available, and free trials have no quota for Azure
OpenAI models. The emulators use the same SDKs and protocols, so the code is the same; what they do
not cover (authentication, RBAC, latency, cost) is stated as a limitation and replaced by a design
and a cost estimate.

## 18. Cosmos DB for NoSQL instead of Azure AI Search
Decision: the note vectors live in a Cosmos DB container (vector policy, cosine, DiskANN index).
Why: Cosmos DB has a local emulator with vector search, and in the target architecture it can also
hold the quiz progress, so one service replaces SQLite and the vector file. Trade-off: no hybrid
BM25 + vector ranking or semantic ranker, which AI Search offers; with 9 chunks this does not matter,
with a large document corpus AI Search would be the better fit.

## 19. Pluggable notes index and secrets, chosen by environment
Decision: `NOTES_BACKEND` (local or cosmos) and `SECRETS_BACKEND` (env or keyvault) select the
implementation; both default to the previous behaviour. Why: the graph depends on an interface
(`search()`, `get_secret()`), not on a service, so the same code runs on my PC, in Compose and in
the cloud. The Key Vault provider is tested only with a fake client; its SDKs are not installed.

## 20. One image, configuration at runtime
Decision: a slim, non-root image built from `uv.lock` with `--locked`; dependencies in a separate
layer; `.env`, notes and data excluded by `.dockerignore` and checked by tests. Why: the same image
can run anywhere, a rebuild after a code change takes seconds, and a published image cannot leak my
key or my notes.

## 21. Endpoint discovery off for the emulator
Decision: the Cosmos client is created with `enable_endpoint_discovery=False` (setting
`COSMOS_ENDPOINT_DISCOVERY`). Why: the emulator advertises `localhost`, which inside Compose points
to the agent's own container; with discovery off the SDK always uses `COSMOS_ENDPOINT`. A multi-region
account would turn it back on.

## 22. Backend comparison in the same session, interleaved and blind
Decision: the two backends answer the same 8 questions alternately in one session; the answers are
shuffled before labelling. Why: comparing with the v1 run of 2026-11-06 would mix the backend with
the chunking fix, the day and possible model drift; interleaving limits drift and blind labelling
limits my own bias. Consequence: the result can show a regression, not prove equivalence; identical
retrieved chunks are the main evidence.

## 23. Cost model with explicit assumptions, prices outside the code
Decision: `scripts/estimate_costs.py` computes the monthly cost from `docs/cost_inputs.json`, where
every price has a source and a date and every assumption is marked as measured or assumed; the
code refuses to run with a missing price. Why: prices change and some were read from secondary
sources; the reader can check and update them without touching code, and a sensitivity run shows
which assumptions matter.

## 24. Structured JSON logs, minimized
Decision: with `LOG_JSON=1` every request writes one JSON line (`"msg": "request"`) with request id,
latency, model time, number of model calls, token counts, estimated cost, route and tool outcomes;
no message text, no notes, secrets redacted. Why: p50/p95 latency and cost per request can be
computed from the logs alone (`scripts/summarize_logs.py`), and the logs of a public demo hold no
personal data. Consequence: a wrong answer cannot be debugged from the logs; the request id
returned to the client links a report to its log line.

## 25. Render Free for the demo, Azure designed only
Decision: the same image runs as a Render Free web service, deployed manually from the public repo;
the Azure architecture (Container Apps, AI Search or Cosmos DB, Blob Storage, Key Vault) stays
designed and costed. Why: zero budget and no payment card; Render runs the image unchanged, so the
Azure design is still valid. Declared limits: spin-down after 15 minutes idle (cold start of 27.8 s
measured), disk reset on every deploy, 512 MB of RAM, one instance. Consequence: good for a demo, not
for real users.

## 26. Conversation memory in the process
Decision: conversation memory stays in the process; the client keeps the `thread_id` and sends it
back. Why: a demo needs short conversations, and a database would add cost and a service to run.
Consequence: memory is lost on restart or spin-down; persistent memory would go to Cosmos DB in the
Azure design.

## 27. Access token, rate limit and input limits
Decision: `/chat` checks, in this order, the access token (constant-time comparison; the service
does not start without it), a rate limit of 10 requests per minute (429 with `Retry-After`), the
input length (413 above 1,000 characters, 422 if empty), the injection filter, then runs the agent
under a lock. Why: cheap checks first, so a rejected request never reaches the model and the free
quota is protected. Consequence: limits are per process and in memory; they reset on restart and
would need a shared store with more than one instance.

## 28. Heuristic prompt injection filter
Decision: three regular-expression rules (ignore the instructions, reveal the system prompt, change
role) reject a message with 400 and log the rule name; Gemini safety settings are set explicitly.
Why: obvious attempts are stopped before the model at zero cost. Consequence: it is a heuristic,
not a security boundary; the agent's tools are read-only, which limits the damage of an injection
that passes.

## 29. Pinned, slim dictionary
Decision: the dictionary is downloaded from a fixed JMdict release with a SHA-256 checksum and saved
without the fields the agent does not use (384 MB to 238 MB). Why: the same input on every build,
and a file that fits in the 512 MB of the hosted service. Consequence: new dictionary entries arrive
only when I update the pinned release.

## 30. Public demo notes, private real notes
Decision: the hosted service reads `demo_notes/` (short notes written for the demo, in the repo);
my handwritten notes stay in `notes/`, ignored by Git. Why: a public service must not expose
personal material. Consequence: answers about notes on the hosted service show the mechanism, not my
real notebook.

## 31. The router as the fine-tuning target
The v1 eval had 3 routing failures, all from a rule I had never written down: conjugated verbs and lesson topics go to the notes, because the dictionary only has dictionary forms. A narrow task with a fixed JSON
output and an automatic metric, where examples can teach a behaviour (not knowledge). Rejected:
fine-tuning the quiz generator, which code already makes correct by construction.

## 32. Synthetic training data, labels by construction, frozen hand-written test
503 training and 58 validation messages generated with Gemini category by category; the label is
the category requested, not the production router's output (otherwise the student would copy the
teacher's errors). Test: the 28 v1 questions plus 30 written before any generation and frozen.
Contamination checks: every spelling and reading of the test's Japanese words, the v1 failure
topics, near copies (trigram Jaccard >= 0.7 or containment >= 0.85). Dropped: 15 duplicates and
19 contaminated messages, plus one removed by hand. Policy and label noise in finetune/LABELING.md.

## 33. TRL + PEFT, 16-bit LoRA on Qwen3-0.6B
Qwen3-0.6B (Apache-2.0) fits a free Colab T4 in fp16 (peak 2.2 GB), so QLoRA's 4-bit base was not
needed and would cost quality on a small model. TRL was tested end to end on CPU before using the
GPU. Standard hyperparameters, no search: r=16, alpha=32, all linear layers (10,092,544 trainable
parameters, 1.7%), lr 2e-4, 3 epochs, batch 16. Loss only on the JSON and the end-of-turn token;
the training prompt is the same string used at inference. fp16 mixed precision with bf16 turned
off by hand (TRL turns it on by default and the T4, compute capability 7.5, has no native bf16).

## 34. Same prompt for the three models, evaluation plan fixed before the predictions
The labelling policy is written in the prompt ("politica"), so the comparison measures the model,
not the prompt: the prompt step comes before fine-tuning. Criteria in finetune/EVAL_PLAN.md,
committed before any prediction.

## 35. When fine-tuning is worth it (week 10 results)
Test set of 58 messages, greedy decoding, Wilson 95% CI, exact McNemar on the same messages.

| | Qwen3-0.6B base | + LoRA | Gemini 3.5 Flash-Lite |
|---|---|---|---|
| Route accuracy | 16/58, 0.28 [0.18, 0.40] | 53/58, 0.91 [0.81, 0.96] | 55/58, 0.95 [0.86, 0.98] |
| Valid JSON | 45/58 | 58/58 | 58/58 (schema-constrained) |
| Median latency | 547 ms (T4) | 1,674 ms right after training; 851 ms reloaded; 772 ms merged (T4, later session) | 1,034 ms (from my PC) |
| Cost per 1,000 requests | $0.071 (first-session latency) | $0.093 merged ($0.184 with the 1,674 ms run) | $0.098 |

Latency medians are computed with `numpy.median` on the saved predictions. The Colab notebook's `summary()` printed the upper middle value (`lat[n // 2]`), 775.6 ms for the merged model; the reloaded run (~850 ms) was not saved, so only that value exists. The base model was not re-measured in the session of the merged model, so its cost ($0.071) uses its first-session latency and is not directly comparable with $0.093.

- Fine-tuning taught the format and the policy: 39 messages right only with LoRA, 2 only with the
  base (p < 0.0001), +0.64 [+0.48, +0.78]. Training took 208 s ($0.02 at list price, $0 on Colab).
- LoRA vs Gemini with the same prompt: 1 vs 3 discordant messages, p = 0.63, difference -0.03
  [-0.10, +0.03]. No evidence of a difference, and n = 58 cannot rule out LoRA being up to 10
  points worse. The pre-registered quality gate is passed (58/58 valid JSON, 2 messages behind).
- Writing the policy in the prompt did most of the work for Gemini: the cheap step comes first.
- Latency is not comparable across Colab sessions. The 3x gap in the first session (547 vs 1,674 ms)
  is not explained by the adapter: reloaded in a later session, the same adapter took 851 ms
  unmerged and 772 ms merged (same 58 routes), a saving of about 9%. My hypothesis (the unmerged
  adapter) was wrong as the main cause; I did not isolate the real one (model state right after
  training, or a shared T4). Not measured: the base model in the same session as the merged run.
- Cost: at full utilisation a merged adapter on one T4 costs about as much as Gemini ($0.093 vs $0.098
  per 1,000 requests). The difference is idle time: a dedicated T4 is about $255/month (GPU only,
  VM excluded) and breaks even with Gemini at about 2.6 million requests/month, close to the
  roughly 3.4 million one T4 could serve one request at a time.

Decision: Gemini stays as the router. LoRA passes the quality gate, but there is no free always-on
GPU, and at demo volume the API costs about $0.10 per 1,000 requests.

Fine-tuning is worth it when: the task is narrow, labels are stable and an eval set exists; a
written policy cannot be carried by the prompt or makes it too long; volume is high (millions of
requests per month) or traffic can be batched; data cannot leave the company or the device; or a
latency budget rules out a network call. It is not worth it at low volume, while the policy is
still changing, for knowledge (that is RAG's job), or without an eval.
Lesson: the decision rule in EVAL_PLAN.md covered quality only; next time cost and latency
thresholds go into the plan before the run, and latency is measured in one session.

Forgetting probe (3 prompts, greedy, qualitative): both models answer in free text, not JSON, so
the adapter did not take over the format. The 0.6B base is already poor in Italian (both wrong on
photosynthesis and on 17 x 3). LoRA wrote one Spanish word and repeated itself once. Three prompts
cannot measure forgetting: no evidence of catastrophic forgetting, and no evidence of its absence.