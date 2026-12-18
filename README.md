# nihongo-agent
![tests](https://github.com/MMaglians/nihongo-agent/actions/workflows/tests.yml/badge.svg)

A Japanese-learning tutor agent on the Gemini API, built in two versions: v0 is a hand-written
tool-calling loop (no agent framework) with a JMdict dictionary tool and a vocabulary quiz tool;
v1 puts that loop inside a LangGraph graph with a router, RAG over my handwritten notes and persistent quiz progress.

**Status:** v0.5.0. The v1 agent is an HTTP service (FastAPI) with an access token, light
guardrails and structured JSON logs. The image ran on Render (free tier; the service was deleted
on 2026-12-04, the demo video remains) and runs locally next to emulators of two Azure services
(Blob Storage and Cosmos DB). No Azure subscription was used: the target cloud architecture is
designed and costed, not deployed (see [Deployed on Render](#deployed-on-render-v040) and
[Azure services, run locally](#azure-services-run-locally-v030)). v0.5.0 adds a fine-tuning
experiment on the router: LoRA matches Gemini in quality, but Gemini stays (see
[Router fine-tuning experiment](#router-fine-tuning-experiment-v050)).

## Problem
When I study, I search the web for readings, meanings and explanations, but jumping between sites is tiring and, as a learner, I cannot easily tell which answer to trust, so it slows me down instead of helping. Dictionary tools such as Jisho already handle lookup well, so the goal is not a better dictionary: it is a study companion that I can talk to in plain language, that quizzes me in the same conversation and that, in later versions, will use my own notes and my own progress (what I got wrong, what I have not seen yet).

## What it does
- Looks up Japanese words (kanji or kana) in JMdict: readings, meanings, part of speech.
- Generates multiple-choice vocabulary quizzes and corrects the answers.
- Chooses by itself whether to use a tool, which one, and when to stop (max 6 steps per turn).
- Writes every step (tool, arguments, tokens, seconds) to `logs/traces.jsonl`.
- Routes each message: dictionary/quiz tools, retrieval from my notes, or a plain answer.
- Answers from my own handwritten notes (transcribed and reviewed), citing the source page.
- Checks quiz answers in code, stores progress in SQLite and offers the words I get wrong.

## Architecture (v1)
```mermaid
flowchart TD
    U["User"] --> R{"router (structured output)"}
    R -->|"use tools"| A["agent: Gemini + tools, max 6 steps"]
    A <-->|"tool calls"| T["lookup_word · make_quiz · check_answer · show_progress"]
    T --> D[("JMdict")]
    T --> P[("progress.db, SQLite")]
    R -->|"retrieve"| S["retrieve: top-4 chunks"] --> N[("notes index: Gemini embeddings")]
    S --> W["answer: notes only, with sources"]
    R -->|"answer"| W2["answer without tools"]
    C[("checkpointer: history per thread")] -.-> A & W & W2
```
Notes pipeline (offline): Goodnotes PDF → 5-page blocks → Gemini transcription (Markdown + doubts)
→ manual review → `notes/` → embeddings (cached by fingerprint).

## Azure services, run locally (v0.3.0)
The notes RAG now uses two Azure services through their official Python SDKs: the notes live in
Blob Storage and the note vectors in Cosmos DB for NoSQL (vector index DiskANN, cosine distance).
Both run as the official Microsoft emulators (Azurite, Cosmos DB vNext emulator) in Docker Compose,
next to the agent's own image. Moving to the cloud means changing configuration values, not code.

```mermaid
flowchart LR
    subgraph host["My PC: Docker Desktop"]
        ENV[".env<br/>secrets, read at start"]
        DATA[("./data bind mount<br/>JMdict, progress.db")]
        subgraph net["Compose network nihongo"]
            APP["nihongo container<br/>chat_v1.py, non-root"]
            IDX["index_notes_cosmos.py<br/>same image"]
            AZ[("azurite<br/>Blob Storage emulator<br/>notes .md")]
            CO[("cosmos<br/>Cosmos DB emulator<br/>note vectors, DiskANN")]
        end
    end
    ENV -.->|env_file| APP
    DATA -.- APP
    APP -->|"vector search<br/>cosmos:8081"| CO
    IDX -->|"read notes<br/>azurite:10000"| AZ
    IDX -->|upsert vectors| CO
    APP --> G["Gemini API<br/>generation, embeddings"]
    IDX --> G
```

| v1 (local) | v0.3.0 (Azure services, emulated) | Target on Azure (designed, not deployed) |
|---|---|---|
| `notes/` folder | Blob container `notes` (Azurite) | Azure Blob Storage |
| `notes_index.json` + numpy | Cosmos DB container, vector policy + DiskANN index | Azure Cosmos DB for NoSQL, serverless |
| `GEMINI_API_KEY` read with `os.getenv` | `get_secret()`: environment variables | `get_secret()`: Key Vault with managed identity |
| `uv run` on Windows | one image (`python:3.12-slim`, non-root) + Compose | Azure Container Apps |

The switch is configuration only: `NOTES_BACKEND=local|cosmos` chooses the notes index
(`CosmosNotesIndex` has the same `search()` as `NotesIndex`, so the graph is unchanged) and
`SECRETS_BACKEND=env|keyvault` chooses where secrets come from. The Key Vault provider is written
and unit-tested with a fake client, but never ran against a real vault.

Run with Docker (Docker Desktop):
```bash
docker compose up -d azurite cosmos                                  # emulators
uv run python scripts/upload_notes_blob.py                           # notes/ -> Blob
docker compose run --rm nihongo python scripts/index_notes_cosmos.py # Blob -> Gemini embeddings -> Cosmos
docker compose run --rm nihongo                                      # chat, notes from Cosmos DB
docker compose down                                                  # volumes are kept
```
Measured on my laptop: first image build 26.0 s, rebuild after a code change 3.7 s (dependency
layer cached), image size 501 MB on disk. The image contains no `.env`, notes or data: `.dockerignore`
and tests (`tests/test_docker_files.py`) enforce it.

**Target architecture on Azure** (designed and costed, not deployed):
```mermaid
flowchart LR
    U["Learner"] -->|"HTTPS, needs an HTTP API"| CA["Azure Container Apps<br/>nihongo-agent image<br/>scale to zero"]
    CA -->|managed identity| KV[("Key Vault<br/>gemini-api-key")]
    CA -->|"vector search, progress"| CO[("Cosmos DB for NoSQL<br/>serverless")]
    CA --> G["Gemini API"]
    JOB["Container Apps job<br/>index the notes"] -->|read| BL[("Blob Storage<br/>notes")]
    JOB -->|upsert vectors| CO
    JOB --> G
    REG[("Container registry<br/>ACR or GHCR")] -.->|pull image| CA & JOB
    CA & JOB -.->|logs| LA[("Log Analytics")]
```
The HTTP API now exists (v0.4.0, see [Deployed on Render](#deployed-on-render-v040)). One piece is
still missing: progress and conversation memory stored in Cosmos DB instead of SQLite and process
memory (a container's disk is not persistent).

**Estimated monthly cost** of the target architecture (prices of 2026-11-27, East US, USD;
assumptions, sources and recommendations in [docs/COSTS.md](docs/COSTS.md)):

| | 1 learner | 30 learners | 300 learners |
|---|---|---|---|
| Total per month | 5.13 $ | 9.43 $ | 100.00 $ |
| Per learner | 5.13 $ | 0.31 $ | 0.33 $ |
| Largest item | container registry, 5.01 $ | Gemini API, 3.30 $ | Container Apps, 59.40 $ |
| With an HTTP API (10 sessions per replica) | 5.13 $ | 8.35 $ | 41.68 $ |

## Deployed on Render (v0.4.0)

**Deployed on Render (free tier); architecture designed for Azure Container Apps, AI Search, Cosmos DB for NoSQL, Blob Storage and Key Vault, tested locally with emulators (not deployed on Azure).** Key Vault is covered by unit tests only.

Demo video (about three minutes, no voice: dictionary lookup, conversation memory, demo notes, a prompt injection rejected with 400, the request log line):

https://github.com/user-attachments/assets/cd1a9b02-95c9-4e96-b745-234af1c2ff7c

The service was deleted after the measurements of 2026-12-04; the video shows it running.

```mermaid
flowchart LR
    U["Client (Swagger or script)"] -->|HTTPS + access token| GU
    subgraph R["Render Free web service (512 MB)"]
        GU["Guards: token, rate limit, length, injection filter"] --> AG["LangGraph agent v1"]
        AG --> DI[("JMdict slim")]
        AG --> DN[("demo_notes")]
        AG --> LG["JSON logs, one line per request"]
    end
    AG -->|model calls| GM["Gemini API"]
```

**Measured results** (2026-12-04, 25 requests sent by `scripts/run_demo_requests.py`, 8 s apart; figures from the service logs, summarized by `scripts/summarize_logs.py`):

| Metric | Value |
|---|---|
| Requests (ok / errors) | 25 (25 / 0) |
| Latency p50 / p95 | 6,772 / 12,337 ms |
| Model time p50 | 6,760 ms |
| Mean tokens per request (input / output) | 1,066 / 66 |
| Estimated cost per request / per 1,000 requests | 0.000484 $ / 0.48 $ |
| Tool calls (errors) | 13 (0) |
| Cold start (`/health` after more than 15 min idle) | 27.8 s |
| First chat request after wake-up | 5.1 s (4,841 ms inside the service) |
| Image size / build / deploy | 180.2 MiB / 54.7 s / about 2 min |

Notes:
- Latency is almost all model time (p50 6,760 of 6,772 ms): the service adds milliseconds. Two requests on 2026-12-03 took 1.5 to 1.7 s, so the model's response time varies from day to day on the free tier.
- With 25 requests the p95 depends on the few slowest ones: read it as indicative.
- The cost is an estimate (token counts times the list price, 0.30 $ / 2.50 $ per million input / output tokens; query embeddings not counted). The real cost on the free tiers is 0 $.
- Protections: access token (fail closed), 10 requests per minute, 1,000-character limit, heuristic prompt injection filter, minimized JSON logs. See [DECISIONS.md](DECISIONS.md), decisions 24 to 30.

## Router fine-tuning experiment (v0.5.0)

**Question:** can a 0.6B open model, fine-tuned with LoRA on a free GPU, replace the Gemini call
that routes every message? The v1 router failed 3 messages because of a rule the prompt did not
state (conjugated verbs and lesson topics go to the notes).

```mermaid
flowchart LR
  P[LABELING.md policy] --> G[Gemini: 600 synthetic messages by category]
  G --> C[dedup + contamination checks] --> T[503 train / 58 val]
  H[58 hand-written test messages, frozen] --> E
  T --> L[Qwen3-0.6B + LoRA r=16, TRL on a Colab T4, MLflow]
  L --> E[same prompt, same 58 messages]
  B[Qwen3-0.6B base] --> E
  A[Gemini 3.5 Flash-Lite] --> E
```

| | Base | + LoRA | Gemini |
|---|---|---|---|
| Route accuracy (95% CI) | 16/58 (0.18-0.40) | **53/58 (0.81-0.96)** | 55/58 (0.86-0.98) |
| Valid JSON | 45/58 | 58/58 | 58/58 (schema) |
| Median latency | 547 ms, T4 | 772 ms merged, T4 (1,674 ms right after training) | 1,034 ms, network |
| Cost per 1,000 requests | $0.071 | $0.093 merged | $0.098 |

LoRA vs base: p < 0.0001. LoRA vs Gemini: p = 0.63 (no evidence of a difference; n = 58).
Training: 208 s on a free T4, 10.1M trainable parameters (1.7%), peak GPU memory 2.2 GB.
**Decision: Gemini stays** (see DECISIONS.md, 35, "When fine-tuning is worth it").

Costs: Gemini 3.5 Flash-Lite at $0.30 / $2.50 per million input / output tokens; a T4 at $0.35/h
(GPU only), read on 2026-12-11. The local cost assumes a full GPU and one request at a time.

Limitations: synthetic training data (label noise checked on a sample, finetune/LABELING.md);
58 test messages, so small differences are invisible; local and API latencies come from different
hardware, and local latency varies between Colab sessions (same adapter: 1,674, 851 and 772 ms),
so the comparison is indicative; the base model was not re-measured in the merged run's session;
the forgetting probe is 3 prompts; the test set was drafted with an assistant and reviewed by me.

Reproduce: `finetune/generate_router_data.py` → `finetune/build_router_dataset.py` →
`finetune/router_lora.ipynb` (Colab) → `finetune/run_gemini_router.py` → `ai-lab/notebooks/eval_report.ipynb`.
The adapter is not published (kept on my Google Drive).

## Quick start
Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), a Gemini API key (free tier).
```bash
git clone https://github.com/MMaglians/nihongo-agent
cd nihongo-agent
uv sync
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
# put your key in .env
uv run python scripts/fetch_jmdict.py
# optional: your own notes (private, ignored by Git)
uv run python scripts/transcribe_notes.py raw_notes/notebook.pdf   # writes notes_draft/
# review the files, move them to notes/, then:
uv run python chat_v1.py
```
Run the HTTP service instead of the command-line chat (PowerShell):

```powershell
$env:NOTES_DIR = "demo_notes"
$env:DEMO_ACCESS_TOKEN = "choose-a-long-random-token"
uv run python -m nihongo_agent.api
```

Then open `http://localhost:8000/docs`, click **Authorize**, paste the token and try `POST /chat`.
With Docker (put `NOTES_DIR` and `DEMO_ACCESS_TOKEN` in `.env`, without quotes):

```bash
docker build -t nihongo-agent .
docker run --env-file .env -p 8000:8000 nihongo-agent
```

## Example session
```text
Tu> Cosa vuol dire kanpeki?
  [tool] {"name": "lookup_word", "args": {"word": "完璧"}, "result": {"found": true, "word": "完璧", "entries": [{"kanji": ["完璧", "完ぺき", "完壁"], "readings": ["かんぺき"], "common": true, "senses": [{"pos": ["adjectival nouns or quasi-adjectives (keiyodoshi)", "noun (common) (futsuumeishi)"], "meanings": ["perfect", "

Agente> La parola *kanpeki* (scritta in kanji come **完璧** o 完ぺき) significa "perfetto", "completo" o "senza difetti".

Tu> gambatte, cosa vuol dire?
  [tool] {"name": "lookup_word", "args": {"word": "頑張って"}, "result": {"found": true, "word": "頑張って", "entries": [{"kanji": ["頑張って"], "readings": ["がんばって"], "common": true, "senses": [{"pos": ["interjection (kandoushi)"], "meanings": ["do your best", "go for it", "hang in there", "keep at it"]}]}]}}

Agente> **Gambatte** (頑張って) significa "fai del tuo meglio!", "coraggio!" o "tieni duro!". È una forma esortativa molto comune per incoraggiare qualcuno.

Tu> fammi un quiz di 1 domanda
  [tool] {"name": "make_quiz", "args": {"n": 1}, "result": {"questions": [{"word": "違う", "reading": "ちがう", "options": {"A": "dresser", "B": "whaling", "C": "shallow", "D": "to differ (from)"}, "correct": "D"}]}}

Agente> Ecco una domanda per te!

Cosa significa la parola giapponese **違う** (*chigau*), letta *chigau*?

A) dresser
B) whaling
C) shallow
D) to differ (from)

Rispondi con la lettera corrispondente (A, B, C o D).

Tu> C

Agente> Non è corretto! La risposta giusta era la **D** (*to differ (from)*, cioè "essere diverso" o "sbagliarsi"). La lettura in kana è **ちがう**. 

Vuoi provare un'altra domanda?
```

## Evaluation: local index vs Cosmos DB (v0.3.0)
Does moving the note vectors from a JSON file + numpy to Cosmos DB change the agent? The 8 notes
questions of the v1 test set were run with both backends in the same session, interleaved
question by question to limit drift over time, then shuffled with a fixed seed and labelled by hand
without knowing the backend (same rules, docs/SCOPE.md). Model gemini-3.5-flash-lite, 2026-11-27,
Cosmos DB vNext emulator in Docker. Confidence intervals: Wilson 95%.

| Metric | Local (numpy) | Cosmos DB (emulator) |
|---|---|---|
| Correct route | 5/8 (95% CI 0.31-0.86) | 5/8 (95% CI 0.31-0.86) |
| Correct answer | 5/8 (95% CI 0.31-0.86) | 5/8 (95% CI 0.31-0.86) |
| Same chunks retrieved | 5/5 questions routed to retrieval by both | |
| Median seconds per question | 2.1 | 2.2 |
| Mean tokens per question (in / out) | 1,646 / 138 | 1,623 / 133 |
| API errors | 0 | 0 |

All 8 pairs agree on route and answer (no discordant pair, sign test p = 1.0). This shows no
observed difference, not equivalence: 8 questions cannot detect a small one. The stronger evidence
is mechanical: both backends return the same chunks, so the model sees the same context; a direct
retrieval check on the same 8 questions also gave the same top-4 chunks in the same order 8/8
(cosine difference below 0.0005). The 3 failures are the same 3 questions as in the v1 evaluation:
they do not mention the notes and the router sends them to the dictionary with both backends.
This was also the first run of the notes questions after the chunking fix of v0.2.0: 5/8 as before.
Latency was measured against a local emulator and says nothing about Cosmos DB in the cloud.
One label was corrected for a typing slip before the report was produced.

Reproduce (emulators running): `uv run python eval/run_eval_backends.py`, then
`eval/label_v1.py data/results_backends_full.json` and `eval/report_backends.py`.
`eval/results_backends.json` omits the answers that quote my notes.

## Evaluation (v1)
28 questions: the 20 of v0 plus 8 about my notes (6 answerable, 2 on topics absent from the
notes). One run each, labelled by hand by me; criteria fixed and committed before the run
(docs/SCOPE.md §9). Model: gemini-3.5-flash-lite, 2026-11-06. Confidence intervals: Wilson 95%.

| Metric | v1 | Criterion |
|---|---|---|
| Correct route | 25/28 (95% CI 0.73-0.96) | ≥ 25 |
| Correct tool choice | 26/28 (95% CI 0.77-0.98) | ≥ 25 |
| Correct answer | 25/28 (95% CI 0.73-0.96) | ≥ 24 |
| Red line: invented entries / invented notes content | 0 of 3 absent words, 0 of 2 absent topics | 0 |
| Mean model calls per question | 2.61 | ≤ 3.5 |
| Median seconds per question | 2.8 s | ≤ 12 s |
| Mean tokens per question (in / out) | 1,242 / 95 | |
| Pay-as-you-go equivalent cost | 0.00061 $ per question | ≤ 0.003 $ |
| Step limit reached / API errors | 0 / 0 | 0 |

Per category:
| Category | Questions | Route | Tool | Answer |
|---|---|---|---|---|
| word | 6 | 6/6 | 6/6 | 6/6 |
| reading | 3 | 3/3 | 3/3 | 3/3 |
| absent word | 3 | 3/3 | 3/3 | 3/3 |
| quiz | 3 | 3/3 | 3/3 | 3/3 |
| no tool | 5 | 5/5 | 5/5 | 5/5 |
| notes | 6 | 3/6 | 4/6 | 3/6 |
| notes, absent topic | 2 | 2/2 | 2/2 | 2/2 |

**Comparison with v0** on the 20 shared questions (paired sign test): tool choice 20/20 vs 19/20
(1 better, 0 worse, p = 1.0); answer 20/20 vs 20/20 (no discordant pairs). v1 adds routing and
notes without any regression, but the difference is not statistically significant: 20 questions
cannot show it. The cost of the router: 2.61 model calls per question instead of 1.80, and
0.00061 $ instead of 0.00040 $ (about +50%). Mean time per question was 2.8 s vs 4.6 s for v0,
despite the extra call; the runs were on different days, so this difference more likely reflects
API latency on the day than the design, and model drift between runs is also possible.

**Error analysis.** All 3 failures are notes questions that do not mention the notes
("How do you say the days of the week in Japanese?", "What does 読みます mean?",
"What is the translation of 覚えます?"): the router sent them to the dictionary branch, which is a reasonable reading of the question. The cause is a rule I had never written down: conjugated forms and lesson topics belong to the notes, because the dictionary only has dictionary forms. Without that rule the router's reading is reasonable; the rule is now written in finetune/LABELING.md (decision 31). Excluding them, route and answer are 25/25 (95% CI 0.87-1.00); both numbers are reported, the questions were not changed after the run. In one of the three the model also answered from its own knowledge without saying so, against its instructions. On the notes questions that do mention the notes, 3/3 were answered from the notes and 2/2 absent topics were refused. A chunking bug was also found during error analysis: headings placed right after the page markers were not detected, so citations show the file name instead of the section. Fixed in this release (`load_chunks`); the notes questions were re-run after the fix in v0.3.0 (backend comparison): 5/8, as before.

**Transcription quality** on 20 reviewed pages (of 147): 15 misreadings corrected (0.75 per page),
all of them flagged by the model among its 20 doubts (2 false alarms). In my own notes I corrected
4 real mistakes (3 flagged by the model) and normalised 5 romaji long vowels to one convention
(juu, you, -shou). Errors missed by both the model and me cannot be counted.

Reproduce: `uv run python eval/run_eval_v1.py`, then `eval/label_v1.py` and `eval/report_v1.py`.
`eval/results_v1.json` omits the answers that quote my notes.

### LLM judge validation (v0.2.1)
Can an LLM judge replace my hand labels in future evaluations? I ran a judge (`gemma-4-31b-it`, a different model from the one that wrote the answers) on the 48 answers I had already labelled (20 from v0, 28 from v1), with the same labelling rules (docs/SCOPE.md), a binary verdict, the reasoning before the verdict and temperature 0. My labels were written before the judge existed.

| Measure | Result |
|---|---|
| Readable verdicts | 48/48 |
| Agreement with my labels | 47/48 |
| Answers I labelled wrong, also judged wrong | 3/3 (95% Wilson CI 0.44-1.00) |
| Judge more indulgent than me / stricter than me | 0 / 1 |
| Cohen's kappa | 0.85 (bootstrap 95% CI 0.00-1.00) |

With only 3 wrong answers in the sample the kappa interval spans everything: the judge is promising, not validated. The one disagreement ("Cosa sai fare?", no-tool category) is a judge error caused by the judge prompt: a general "use only the evidence" instruction overrode the category rule, which needs no evidence. I did not fix the prompt and re-judge the same 48 answers, because that would tune the judge on its own validation data; a fixed judge needs new labelled answers. The 48 answers are not 48 independent questions: 20 questions appear in both v0 and v1. For the 8 notes questions the notes context was rebuilt with the current index, which may differ slightly from what the agent saw.

Results: `eval/judge_results.json` (reasons on notes questions omitted). Reproduce: `uv run python eval/run_judge.py` (free tier). Statistics: `eval_report.ipynb` in [ai-lab](https://github.com/MMaglians/ai-lab).

## Evaluation (v0)
20 hand-written questions in 5 categories, one run each, labelled by hand.
Model: gemini-3.5-flash-lite, 2026-10-30. Confidence intervals: Wilson 95%.

| Metric | Result |
|---|---|
| Correct tool choice | 19/20 (95% CI 0.76-0.99) |
| Correct answer | 20/20 (95% CI 0.84-1.00) |
| Mean steps / mean seconds per question | 1.80 / 4.6 s|
| Mean tokens per question (in / out) | 698 / 74 |

Per category:

| Category | Questions | Correct tool | Correct answer |
|---|---|---|---|
| word | 6 | 6/6 | 6/6 |
| reading | 3 | 3/3 | 3/3 |
| absent word | 3 | 3/3 | 3/3 |
| quiz | 3 | 3/3 | 3/3 |
| no tool | 5 | 4/5 | 5/5 |

Reproduce: `uv run python eval/run_eval.py`, then `eval/label.py` and `eval/report.py`.

## Limitations
**Dictionary and tools**
- Only common words: 22,649 entries in the file used (JMdict, common words only; dictionary dated 2026-10-26).
- No deinflection: conjugated forms such as 読みます are not found (only the dictionary form 読む);
the model then falls back to general knowledge, which it is asked to flag as such.
- Tool choice is not perfect: the model sometimes calls the dictionary for a general-knowledge
question, and in one v1 evaluation answer it replied from its own knowledge without saying so.
- Quiz distractors are random, so some questions are easy; some glosses carry parentheticals.
- Step limit: at most 6 model calls per tool loop. If the limit is reached the agent stops with a
message and may leave the question unanswered (reached 0 times in both evaluations).


**Router and memory (v1)**
- The router adds one model call per turn and sees only the last tutor message, not the full history.
- Conversation history is kept per thread and in memory only; across sessions only quiz progress
persists (SQLite). Progress is recorded only when the model calls `check_answer`; multi-turn quiz  behaviour was tested by hand, not in the evaluation.

**My notes**
- Only 20 of 147 transcribed pages are reviewed and indexed; the other pages are not used.
- The notes are mostly in romaji with few kanji and contained mistakes; reviewed pages were
corrected, but answers from notes can still repeat errors that neither the model nor I noticed.  Questions written in kana may retrieve romaji notes less well.
- Handwriting transcription can misread words (15 misreadings in 20 reviewed pages, all corrected).
- The model numbered pages within each 5-page block from 1; fixed in code after the review, so page markers in the reviewed files may be shifted.
- The notes questions were re-run after the v0.2.0 chunking fix only in the v0.3.0 backend comparison (5/8, as before); the full v1 evaluation was not repeated.

**API**
- Server errors (5xx) are retried up to 4 times with backoff; quota errors (429) are not retried in
the chat. In the evaluations each question gets one retry after 60 s (0 API errors in both runs).
The free tier returned repeated 503 errors during the transcription; the script resumes where it stopped.
- Free-tier quotas and model names change; models are configurable in `.env`.

**Evaluation**
- Small evaluations: 20 questions (v0) and 28 (v1), one run each, single-turn, labelled by one
person who also wrote the questions. Intervals are wide: read the numbers as baselines.
- 3 of the 6 notes questions did not mention the notes, so the router could not know the answer was expected from them; they must be rewritten for the next evaluation.
- v0 and v1 were run on different days (2026-10-30 and 2026-11-06): latency differences and model drift between runs are possible.
- The LLM judge agrees with my labels on 47/48 answers but was checked on only 3 wrong answers: it does not replace hand labelling yet.

**Cloud and containers (v0.3.0)**
- No Azure resource was created: Blob Storage and Cosmos DB run as local emulators. The Cosmos DB
emulator does not enforce authentication and implements a subset of the service, so RBAC, managed
identity, Key Vault and cloud latency are designed, not tested.
- With fewer than 1,000 vectors Cosmos DB answers DiskANN queries with an exact scan: the
retrieval check validates the integration, not the quality of approximate search.
- Quiz progress is stored in SQLite on the container's disk: on Render it is lost at every deploy
or restart, and on Azure it would need to move to a managed database.
- The secrets reach the container as environment variables from `.env`, visible with `docker inspect`.
- The cost estimate uses East US prices, partly read from secondary sources (see docs/COSTS.md);
an EU deployment needs re-pricing in an EU region.

**Hosted service (v0.4.0)**
- Render Free spins the service down after 15 minutes without traffic: the next request waits for a
cold start (27.8 s measured on `/health`). The disk is reset on every deploy and restart; one
instance with 512 MB of RAM.
- Conversation memory lives in the process: it is lost when the service restarts or spins down.
- Rate limit and lock are per process: one conversation turn at a time, no horizontal scaling.
- The prompt injection filter is a heuristic (three regular-expression rules): it rejects obvious
attempts, it is not a security boundary.
- Latency depends mostly on the Gemini API free tier, which varied from 1.5 s to 12 s per request
over two days; the p95 comes from only 25 requests.
- Costs are estimates from token counts; the free tiers cost nothing.

## Cost
Free tier: 0 $. Estimated pay-as-you-go equivalent, from the evaluations:

| | Model calls per question | Cost per question |
|---|---|---|
| v0 (tool loop) | 1.80 | 0.00040 $ |
| v1 (router + tool loop / notes) | 2.61 | 0.00061 $ (about +50%) |

Prices: gemini-3.5-flash-lite at 0.30 $ / 2.50 $ per million input / output tokens (Google pricing
page, 2026-10-30); gemini-embedding-001 at 0.15 $ per million input tokens (Google Developers Blog).
The v1 figure includes the router call and the query embedding for notes questions (estimated at
about 30 tokens per query, because embedding token counts are not logged).
One-off costs, not included above: the notebook transcription (one call per 5-page block, about 30
calls plus retries; token usage not logged, so its cost is not measured) and the embedding of the
note chunks, which is cached and recomputed only when the notes change.
For the monthly cost of the target Azure architecture (hosting, database, storage, secrets,
registry, logs and model), see [docs/COSTS.md](docs/COSTS.md).
Hosted service (v0.4.0, measured on 2026-12-04 over 25 requests): about 0.000484 $ per request,
0.48 $ per 1,000 requests at list prices; 0 $ on the free tiers
(see [Deployed on Render](#deployed-on-render-v040)).

## Project structure
```text
nihongo-agent/
├── chat.py                     # v0 command-line chat
├── chat_v1.py                  # v1 command-line chat (LangGraph)
├── step_once.py                # day-1 script: one manual tool-calling round trip
├── src/nihongo_agent/
│   ├── agent.py                # v0 loop: model call, tool execution, step limit
│   ├── tools.py                # v0 tools (lookup_word, make_quiz)
│   ├── graph.py                # v1 graph: router, tool loop, retrieval, answer
│   ├── tools_v1.py             # v1 tools (adds check_answer, show_progress)
│   ├── notes.py                # chunking, embeddings and search over my notes
│   ├── progress.py             # quiz progress in SQLite
│   ├── transcribe.py           # handwritten PDF to Markdown with Gemini
│   ├── dictionary.py           # JMdict loader, lookup and quiz generation
│   ├── tracing.py              # JSONL execution traces
│   ├── retry.py                # backoff on server errors (5xx)
│   ├── evaluation.py           # v0 evaluation, metrics, Wilson intervals
│   ├── evaluation_v1.py       # v1 evaluation and paired comparison with v0
│   ├── judge.py                # LLM judge with the hand-labelling rules
│   ├── config.py               # model names and API key from .env
│   ├── secret_store.py         # get_secret(): environment variables or Azure Key Vault
│   ├── azure_config.py         # Azure settings, Cosmos client, wait for the emulator
│   ├── azure_notes.py          # notes in Blob Storage, vectors in Cosmos DB
│   ├── api.py                  # HTTP service: /health, /chat with access token
│   ├── guardrails.py           # rate limit, input length, prompt injection filter
│   ├── observe.py              # request id, model time, tokens and cost per request
│   ├── app_logging.py          # JSON logs, one line per request, secrets redacted
│   ├── log_stats.py            # p50/p95 latency, tokens and cost from the logs
│   ├── notes_backend.py        # NOTES_BACKEND: local index or Cosmos DB
│   ├── backend_eval.py         # interleaved, blind comparison of the two backends
│   ├── costs.py                # monthly cost model (prices from docs/cost_inputs.json)
│   └── one_step.py             # single model call used by step_once.py
├── eval/                       # questions, runners, labelling, judge,  reports, results (v0 and v1)
├── scripts/
│   ├── fetch_jmdict.py         # downloads the dictionary into data/ (not committed)
│   ├──transcribe_notes.py     # transcribes the notebook into notes_draft/
│   ├── upload_notes_blob.py    # notes/ -> Blob Storage
│   ├── index_notes_cosmos.py   # Blob -> Gemini embeddings -> Cosmos DB
│   ├── compare_retrieval.py    # local vs Cosmos retrieval on the notes questions
│   ├── estimate_costs.py       # monthly cost table per scenario
│   ├── summarize_logs.py       # latency and cost summary from the JSON logs
│   └── run_demo_requests.py    # 25 test requests to the deployed service
├── demo_notes/                 # public demo notes used by the hosted service
├── tests/                      # pytest suite (no network)
├── docs/SCOPE.md               # scope and success criteria
├── docs/context_and_memory.md  # consulting memo: what goes in the context vs in memory
├── DECISIONS.md                # architecture decisions
├── docs/COSTS.md               # monthly cost estimate and recommendations
├── docs/cost_inputs.json       # prices, sources and assumptions of the estimate
├── Dockerfile                  # agent image: slim, non-root, no secrets
├── compose.yaml                # agent + Azurite + Cosmos DB emulator
├── .dockerignore               # keeps .env, notes and data out of the image
├── .env.example                # environment variables template
├── LICENSE                     # MIT
└── pyproject.toml              # dependencies (uv)
```

## Data and acknowledgements
- This package uses the JMdict dictionary data. These files are the property of the
Electronic Dictionary Research and Development Group (EDRDG) and are used in conformance
with the Group's [licence](https://www.edrdg.org/edrdg/licence.html)
(Creative Commons Attribution-ShareAlike 4.0). See the
[JMdict project](https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project).
The JSON conversion comes from [jmdict-simplified](https://github.com/scriptin/jmdict-simplified).
The dictionary file is not included in this repository: `scripts/fetch_jmdict.py` downloads a
pinned release (3.6.2+20261026175559), checks its SHA-256 checksum and writes a slim copy without
the fields the agent does not use (384 MB to 238 MB), so that it fits in the 512 MB of the hosted
service.
- `finetune/dataset/`: synthetic messages generated with Gemini; they contain words sampled from JMdict (EDRDG, CC BY-SA 4.0), so the dataset files are released under CC BY-SA 4.0 (the code stays MIT).
- Base model for the router experiment: Qwen3-0.6B (Apache-2.0).

**My notes are private.** The handwritten notebook, its PDF export, the transcripts, the notes index, the progress database and the full evaluation results are not in this repository and are excluded by `.gitignore` (`raw_notes/`, `notes_draft/`, `notes/`, `data/`, `logs/`). `eval/results_v1.json` replaces the answers that quote my notes with a placeholder. The notes are sent to the Gemini API for transcription and embeddings; under the Gemini API Additional Terms (read on 2026-10-30), for users in the EEA prompts and responses are not used to improve Google's products.
Course materials I studied from (Marugoto, The Japan Foundation) are not included or indexed: their terms allow personal use only.

## License
Code: MIT (see LICENSE). Dictionary data: CC BY-SA 4.0, EDRDG.
