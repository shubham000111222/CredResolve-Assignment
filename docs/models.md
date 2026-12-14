# Models: what is selected, why, and what has actually been measured

Every number here is produced by running code in this repository. Anything requiring a
hosted provider is marked **Not yet run** — `api.openai.com` is unreachable from the
environment this was built in, so model *quality* is unmeasured while model *plumbing*
(routing, fallback, retries, cost accounting, judge wiring) is exercised by the tests.

## 1. The ladder

| Role | Model | Why | Config |
|---|---|---|---|
| Primary chat | `gpt-4o-mini` | Cheapest model that reliably emits valid tool-call JSON; the conversation is short and tool-heavy, so latency and cost dominate quality | `config/models.yaml: routing.chat.primary` |
| Fallback chat | `gemini-2.0-flash` | Different provider, so an OpenAI outage is survivable; same OpenAI-compatible surface means one SDK | `routing.chat.fallback` |
| Escalation | `gpt-4o` | Reserved for turns where a wrong answer costs money (see §2) | `routing.chat.escalate` |
| Analysis / planner / report | `gpt-4o-mini` | Structured extraction with a schema; mistakes are caught by validation and fallbacks | `routing.*` |
| Judge | `gpt-4o` | Must not be the agent's own model, or the judge inherits the agent's blind spots | `routing.judge` |
| Embeddings | `text-embedding-3-small` | Good recall/price for a 68-chunk corpus | `routing.embed.primary` |
| Offline embedder | `hash-embedder-v1` | Deterministic, zero-dependency, keeps the demo reproducible; deliberately weaker | `routing.embed.fallback` |

Provider choice is data, not code: `app/agent/llm.py` builds any OpenAI-compatible endpoint
from `providers.*.base_url` + the key named in `api_key_env`. Swapping models is a YAML edit
(see `docs/OWNERSHIP.md` §9).

## 2. When the router escalates

Deterministic rules in `app/agent/router.py`, thresholds in `config/models.yaml` under
`router.escalate_when`:

- guardrail confidence below **0.55**;
- **2** failed verification checks in one turn;
- lead score above **0.8** (high-value, e.g. Apex buyer);
- always, for purposes listed in `always_for` (used for demos).

Every decision is logged with the reason, and `llm_calls.fallback_used` records when the
fallback provider answered instead of the primary.

## 3. Measured: orchestration overhead

From `docs/results/benchmark.md` (`python -m benchmarks.run_benchmark`, 2 vCPU, offline mock
so no network time is included — these are the milliseconds Aria adds around a model call):

| Measurement | Result |
|---|---:|
| Turn latency p50 / p95 | **37.7 ms / 51.5 ms** |
| Throughput, 8 workers | **24.1 turns/s** |
| Concurrent p95 | 424.9 ms |
| Concurrent errors | **0** |
| Retrieval p50 / p95 | 7.6 / 8.6 ms |
| Daily report generation | 38.1 ms |

Read this as the floor: a hosted model adds its own latency and tokens. It is here because
"how much overhead does the agent add?" is the part of latency this repository controls.

## 4. Measured: retrieval and scoring

- Retrieval, `hash-embedder-v1`, 20 paraphrased questions: **75% top-1 / 90% top-3**
  (`docs/results/retrieval_eval.md`, misses named per question).
- Lead scoring, synthetic outcomes, logistic regression vs gradient boosting:
  **AUC 0.646 / Brier 0.117** for the selected model (`docs/results/scoring_metrics.md`),
  trained on synthetic data and labelled as such.
- Calibration, drawn from the same held-out binning: [`docs/results/calibration.svg`](results/calibration.svg)
  (`python -m scripts.calibration_plot`, hand-rendered SVG — no plotting dependency). The
  curve sits close to the diagonal in the mid bins and is thin at the top, which is what a
  0.65 AUC on 49 held-out rows looks like; it is not evidence of production calibration.

Both of these are teacher-free measurements: they need no provider key, so they are real.

## 5. Not yet run: the cross-model comparison the brief asks for

The harness exists — `python -m benchmarks.compare_models` runs the same fixed turn set
through every model in `config/models.yaml`, records latency, tool-call validity, tokens and
cost per turn, and writes `docs/results/model_comparison.md`. Without a key each hosted model
is recorded as **not_run** rather than estimated; only the offline mock is measured.

| Model | Tool-call validity | Mean tokens/turn | Latency p50 | Cost / turn | Status |
|---|---|---:|---:|---:|---|
| offline-mock | measured by test suite | 0 | 37.7 ms | ₹0.00 | **measured (mock)** |
| gpt-4o-mini | — | — | — | — | **Not yet run** (no key) |
| gemini-2.0-flash | — | — | — | — | **Not yet run** (no key) |
| gpt-4o | — | — | — | — | **Not yet run** (no key) |

Embedding comparison (recall@5, hash vs `text-embedding-3-small`) is likewise
**Not yet run**; the offline number in §4 is the floor, not the target.

## 6. The trade-off, stated as a decision

- **Latency vs quality.** A tool-calling turn is 2–4 model round trips; the mini model keeps
  p50 interactive. Escalating every turn to `gpt-4o` roughly triples cost per conversation
  (§`docs/unit_economics.md`) for quality nobody has measured yet on this data.
- **Reliability vs cost.** The fallback provider is a different vendor on purpose. One SDK,
  two vendors, no LangChain — `app/agent/llm.py` is ~40 lines of provider construction plus
  retry/backoff (`tenacity`) and per-call logging.
- **Reproducibility vs realism.** The mock provider makes CI deterministic and every
  committed artefact regenerable; the price is that quality claims stay unmeasured until a
  key exists. That trade is made explicit in `README.md` and `docs/limitations.md` rather
  than hidden behind a benchmark that would look more impressive and mean less.

## 7. How to produce the missing table

```bash
export OPENAI_API_KEY=…  GEMINI_API_KEY=…
python -m benchmarks.compare_models     # writes docs/results/model_comparison.md
make eval                              # judge scores now run instead of skipping
python -m scripts.unit_economics       # cost table re-derived from real llm_calls
```

Nothing else needs changing: the judge, the fallback chain and the cost accounting are
already wired to whatever the config names.
