# Model comparison

_Python 3.11.2 · Linux-6.1.158+-x86_64-with-glibc2.36 · live provider: False_

The same 12 tool-heavy turns through every chat model in `config/models.yaml`. A model with no key is reported as `not_run`; nothing here is estimated.

| Model | Status | Tool calls | Tool error rate | LLM calls | Failed calls | Tokens in/out | p50 | p95 | ₹/turn |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| `gpt-4o-mini` | **not_run** — no OPENAI_API_KEY in this environment | — | — | — | — | — | — | — | — |
| `gemini-2.0-flash` | **not_run** — no GEMINI_API_KEY in this environment | — | — | — | — | — | — | — | — |
| `gpt-4o` | **not_run** — no OPENAI_API_KEY in this environment | — | — | — | — | — | — | — | — |
| `mock` | measured | 10 | 0.0% | 34 | 0 | 47345/882 | 50.2 ms | 84.9 ms | ₹0.0 |

## Embeddings (recall@5 on the retrieval eval set)

| Embedder | recall@5 | Status | Note |
|---|---:|---|---|
| hash-embedder-v1 (offline) | 100.0% | measured | vector+keyword hybrid over 68 chunks |
| text-embedding-3-small | — | not_run | no provider key in this environment |

Read the mock row as the cost and latency floor of the orchestration, not as model
quality. Quality comparisons need a key; see `docs/models.md` §5.

Reproduce with `python -m benchmarks.compare_models`.
