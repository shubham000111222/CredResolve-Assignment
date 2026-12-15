# Measured results

Every file here is written by code in this repository. None of these numbers were typed by
hand, and nothing is included that was not actually run. The provider was the offline mock
(`provider: offline-mock`), so these measure the system, not a hosted model's quality.

| File | What it shows | Produced by |
|---|---|---|
| `eval_summary.md` | 7/7 scenarios and 12/12 guardrails passing | `make eval` |
| `eval_scenarios.json` | per-scenario checks, replies, latencies | `make eval` |
| `eval_guardrails.json` | per-case forbidden/required patterns and outcomes | `make eval` |
| `eval_judge.json` | `not_run` — judge needs a live provider | `make eval` |
| `retrieval_eval.md` | 75% top-1, 90% top-3 over 20 paraphrased questions | `python -m eval.retrieval_eval` |
| `scoring_metrics.json` | AUC 0.646 / Brier 0.117, leakage experiment documented | `python -m app.scoring.train` |
| `benchmark.md` | turn latency, concurrency, retrieval, report timing | `python -m benchmarks.run_benchmark` |
| `unit_economics.md` | measured tokens priced at list rates; funnel; break-even | `python -m scripts.unit_economics` |
| `e2e_smoke.json` | 13 HTTP steps from ingestion to report, all passing | `make e2e` |
| `sample_report.md` / `.html` | the daily management report, generated from the demo DB | `make report` |
| `demo_transcript.md` | The seven mandatory scenarios, as real replies | `make demo-transcript` |
| `coverage.md` | 89.6% line coverage, weakest modules first | `make coverage` |
| `postgres_verify.md` | 8/8 DDL checks, migrations and 13/13 HTTP steps on a real PostgreSQL | `make pg-verify` |
| `judge_agreement.md` | `not_run` — 0 of 20 human labels filled in | `python -m eval.judge_agreement` |
| `personas.md` | 20/20 scripted personas | `make personas` |
| `../screenshots/hero.gif` | eight seconds of the console, frame by frame | `make screenshots` |
| `../screenshots/*.png` | six stills of the running app | `make screenshots` |

## Reading the numbers honestly

- **Latency** excludes live model time (mock provider). It is the overhead Aria adds:
  orchestration, tools, guards, analysis, database.
- **Costs** use measured token counts and list prices from `config/models.yaml`. They are
  not an invoice.
- **Retrieval and scoring** were measured against the data in this repository: 12 KB
  documents and 195 synthetic outcomes. Both are small; treat them as directional.
- **Conversion rates** come from replayed synthetic conversations, which are more
  cooperative than real customers.

## Regenerating everything

```bash
make seed && make demo-data      # fresh synthetic base + a week of activity
python -m scripts.demo_conversations
make eval && make e2e
python -m eval.retrieval_eval
python -m app.scoring.train
python -m benchmarks.run_benchmark
python -m scripts.unit_economics
make report
```
