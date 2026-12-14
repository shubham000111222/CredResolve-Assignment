# Brief coverage

A line-by-line answer to "is everything implemented?". Each row names the artefact that
proves it, and every status was checked by running the code in this checkout on 2026-12-14,
not by reading the README.

**Status vocabulary.** **Done** — implemented and exercised, artefact committed.
**Partial** — implemented but something real is missing, stated in the row.
**Not run** — the code exists and would run, but needs a key, a browser or a deploy account
this environment does not have. **Missing** — genuinely absent.

Summary: **the product and the pipeline are complete; the hosted-model evidence surface is
not.** Of the 65 rows below, **52 are done, 8 partial, 4 missing, 1 not run** — and every
partial/missing row names the specific thing that is absent.

---

## A. Working rules and repo hygiene

| # | Requirement | Status | Evidence |
|---|---|---|---|
| A1 | Phased build with small Conventional Commits, 40+ of them | **Done** | 77 commits on `main`; `git log --oneline` |
| A2 | Never fabricate results; unrun things say "Not yet run" | **Done** | `docs/results/*` all generated; `docs/models.md` §5, `docs/limitations.md` |
| A3 | No LangChain / LlamaIndex / CrewAI; explicit loop | **Done** | ADR-001; `app/agent/orchestrator.py` (541 lines); dependency list |
| A4 | LLM decides, deterministic code enforces | **Done** | `app/agent/guardrails.py`, `reply_guard.py`, `policy_engine.py`; ADR-004 |
| A5 | Synthetic data only; nothing reaches a real person | **Done** | simulated outbound default, allowlist, `policy.yaml` |
| A6 | Everything configurable via env / `config/` | **Done** | `config/{business,policy,models}.yaml`, `app/settings.py` |
| A7 | Type hints, pydantic, ruff+black, pytest, files < 300 lines | **Partial** | enforced in CI; three files exceed 300 lines: `orchestrator.py` 541 (the loop the brief asks to read), `tool_actions.py` 582, `mock_llm.py` 589 (the test double) |
| A8 | Hot-editable catalogue/policy/KB | **Done** | `catalog_overrides`, `policy_overrides`, admin routes, `make index`; `test_hot_edit.py` |
| A9 | Ambiguity → simplest option + ADR | **Done** | 15 ADRs in `docs/decisions.md` |

## B. Project parameters and data

| # | Requirement | Status | Evidence |
|---|---|---|---|
| B1 | Ather catalogue with prices, specs, warranty, finance, source, snapshot date, `verified` | **Done** | `data/catalog.json` (5 scooters, 3 plans, accessories, `meta.snapshot_date`) |
| B2 | Disclaimer + `docs/TODO_VERIFY.md` for unverified values | **Done** | `meta.disclaimer`, `docs/TODO_VERIFY.md` (checked vs not-checked) |
| B3 | Competitors with confidence + source, no disparagement | **Done** | `data/competitors.json`; `test_channels.py`; scenario 2 |
| B4 | KB of ~12 documents incl. "what we never promise" | **Done** | `data/kb/*.md` (12), 68 chunks |
| B5 | `docs/business.md` with segments, journey, objections, assumptions, KPI levers | **Done** | `docs/business.md` (Mermaid flow, labelled assumptions) |
| B6 | `data/leads_seed.csv` ~200 with edge cases | **Done** | 198 rows → 190 accepted, 4 duplicates, 6 quarantined |
| B7 | `data/synthetic_outcomes.csv` for scoring | **Done** | present; `scoring/train.py` |

## C. Agent

| # | Requirement | Status | Evidence |
|---|---|---|---|
| C1 | Opt-out gate before the model, multilingual, false-positive safe | **Done** | `guardrails.detect_opt_out`; `test_optout.py` incl. "don't stop the booking" |
| C2 | Consent / quiet hours / allowlist gate | **Done** | `channels/router.py`, `policy_engine.py`; send-time re-check |
| C3 | Context: facts, summary, last turns, open follow-ups, simulated clock | **Done** | `app/agent/memory.py`, `context.py`; scenario 4 |
| C4 | Tool loop, max 6 steps, per-step timeout | **Done** | `orchestrator.py`, `policy.attempts` |
| C5 | Numeric verifier + regenerate-then-fallback + flags | **Done** | `reply_guard.py`, `hallucination_flags`; golden QA grounding **100%** |
| C6 | 19 tools incl. booking, payments, discount, escalation, opt-out | **Done** | `app/agent/tools.py`; 44 handler tests |
| C7 | Failure injection per tool | **Done** | `app/reliability/inject.py` (`tool_error[:name]`); admin toggle |
| C8 | Fact conflicts (budget vs price) surface as a clarifying question | **Done** | `memory.py`; scenario 5 |
| C9 | Model routing with logged decisions | **Done** | `app/agent/router.py`, `config/models.yaml`, `llm_calls` |
| C10 | Prompt-injection resilience with tests | **Done** | `test_reply_guard.py`; guardrail case `prompt_injection` |

## D. Follow-ups, ingestion, analysis, scoring

| # | Requirement | Status | Evidence |
|---|---|---|---|
| D1 | Planner JSON → deterministic policy clamp → sender | **Done** | `followups/*`; policy_decision_json on every row |
| D2 | Caps, gaps, quiet window, stop rules, escalation rules | **Done** | `config/policy.yaml`; `test_followups.py` |
| D3 | Idempotent sends, claim-based rows, dead-letter after 3 | **Done** | `worker.py` status transitions; `test_followups.py` |
| D4 | Simulated clock endpoints for the live demo | **Done** | `/admin/clock/advance`, `/reset`; dashboard card |
| D5 | CSV + HMAC webhook ingestion, normalisation, dedupe, quarantine | **Done** | `ingestion/*`; `test_webhook.py`, seed counts |
| D6 | Scoring: two models compared, explainable, rules fallback | **Done** | `docs/results/scoring_metrics.md` (AUC 0.646 / Brier 0.117) |
| D7 | Calibration plot in `docs/models.md` | **Partial** | metrics + selected model documented; **no calibration plot** (matplotlib output not committed) |
| D8 | Post-conversation analysis: intent, sentiment, objections, disposition, loss reason | **Done** | `app/analysis/*`; report loss reasons |

## E. Reporting and dashboard

| # | Requirement | Status | Evidence |
|---|---|---|---|
| E1 | Daily report from SQL aggregates, scheduled and on demand, one path | **Done** | `reporting/deliver.py`; scheduler + admin button + CLI |
| E2 | LLM insights verified against aggregates, regenerate/strip | **Done** | `insights.py`, `verify.py`, `test_report_narrative.py` |
| E3 | HTML + Markdown + email delivery + archive | **Done** | `docs/results/sample_report.{md,html}` |
| E4 | Report ships with numbers when the model fails | **Done** | template narrative path, tested |
| E5 | 10-page dashboard incl. admin, eval, AI Ops, escalation inbox | **Done** | `dashboard/views/*`; `test_dashboard_smoke.py` render-tests all 10 |
| E6 | "Generate report now" uses the scheduler's path | **Done** | `dashboard/views/reports.py` → `generate_and_deliver` |

## F. Evaluation and reliability

| # | Requirement | Status | Evidence |
|---|---|---|---|
| F1 | Golden product QA, 50+ with expected facts | **Done** | `eval/golden_qa.jsonl` (50, generated from the catalogue), runner + `docs/results/golden_qa.md`: **86% accuracy, 100% grounding** |
| F2 | Persona simulation, 20+ personas incl. Hinglish/rude/fleet | **Missing** | 7 scripted mandatory scenarios exist (`eval/scenarios.py`); no LLM-played personas. Blocked on a live model to be meaningful — see `docs/limitations.md` |
| F3 | Judge with rubric, judge ≠ agent model | **Partial** | `eval/rubrics.yaml` + `eval/judge.py` (dimension weights, hard fails). Judge **Not yet run** — no key |
| F4 | Judge–human agreement (kappa) | **Partial** | `eval/human_labels.csv` (20 sampled turns, **labels intentionally blank**), `judge.agreement()` computes kappa. Needs a human to score 20 rows |
| F5 | Metrics: accuracy, hallucination, qualification, objection, conversion, compliance, cost, latency | **Done** | `docs/results/eval_summary.md`, `golden_qa.md`, `benchmark.md`, `unit_economics.md` |
| F6 | Chaos: provider down, both down, timeout, malformed JSON, tool error, DB slow, embeddings down | **Done** | `tests/integration/test_chaos.py` (8 tests) asserting graceful behaviour **and** AI Ops visibility |
| F7 | Improvement loop demonstrated with real runs | **Done** | retrieval 75% → **90%** top-1, 0 regressions: `app/rag/retriever.py:expand_query`, `eval/compare.py`, `docs/results/eval_before_after.md` |
| F8 | `mine_failures.py` grows the eval set from real failures | **Done** | `eval/mine_failures.py` → 38 candidates from 200 turns (`docs/results/mined_failures.json`) |
| F9 | CI gate on opt-out/discount compliance + verifier tests | **Done** | `.github/workflows/ci.yml` + `eval/configs/ci_smoke.yaml --gate` |
| F10 | Benchmarks: 2-3 chat models + 2 embedders on a fixed turn set | **Partial** | `benchmarks/compare_models.py` runs the fixed 12-turn set and **writes `not_run` for keyed models**; mock measured (p50 74 ms). Real comparison needs keys |

## G. Demo, security, economics, deployment

| # | Requirement | Status | Evidence |
|---|---|---|---|
| G1 | Scenario launcher + `demo_scenarios.py` + `demo_script.md` | **Done** | `app/admin/scenarios.py`, `scripts/demo_scenarios.py`, `docs/demo_script.md` |
| G2 | `OWNERSHIP.md` playbook for live changes | **Done** | `docs/OWNERSHIP.md` (12 sections, exact files/commands) |
| G3 | Secrets in env, admin token, rate limit, PII masking, audit | **Done** | `observability.mask_pii`, `rate_limit`, `audit_log`; `docs/security_privacy.md` |
| G4 | Unit economics from real `llm_calls` + sensitivity | **Done** | `docs/unit_economics.md` (₹0.33/conversation, sensitivity table) |
| G5 | Docker + compose + render.yaml + health checks | **Partial** | files written and documented; **never built** (no Docker daemon here) |
| G6 | Live URLs in README | **Not run** | `<<PASTE_RENDER_URL>>` placeholder; nothing deployed |
| G7 | Screenshots via Playwright | **Missing** | `playwright` is not installable in this sandbox (browser CDN unreachable); stated in `docs/limitations.md` #14 |
| G8 | Postgres + pgvector path | **Partial** | compose uses `pgvector/pgvector:pg16`; embeddings stored as JSON with the pgvector migration documented in ADR-002 — the Postgres path is untested here |
| G9 | Voice (Whisper/TTS) stretch | **Missing** | deliberately out of scope; recorded as stretch |

## H. README

| # | Requirement | Status | Evidence |
|---|---|---|---|
| H1 | Title, value prop, badges, live links, 60-second TL;DR | **Partial** | all present except a real live URL |
| H2 | Hero GIF / screenshot | **Missing** | no browser automation (G7) |
| H3 | Feature list mapped to the brief's checklist | **Done** | `README.md` §1 and this document |
| H4 | Architecture diagram + "LLM decides, code enforces" | **Done** | README §3, `docs/architecture.md` |
| H5 | Model selection and benchmark tables | **Done** | `docs/models.md`, `docs/results/model_comparison.md` |
| H6 | Evaluation, failure matrix, economics, quickstart, deployment, repo map, demo walkthrough, limitations | **Done** | README §5–§19 |

---

## What was closed today, and what is left

Closed in this pass (all with artefacts): golden QA (50 cases, runner, results),
`rubrics.yaml` + weighted scoring + kappa, chaos suite (8 tests), `mine_failures.py`
(38 candidates), `compare.py` + a real retrieval improvement (75% → 90% top-1, no
regressions), `compare_models.py` (honest `not_run` rows), `docs/OWNERSHIP.md`,
`docs/models.md`, `docs/unit_economics.md`, `human_labels.csv` (sample only), and the
Make targets for all of it.

Two product defects were found while building the above, and fixed:

1. The mock answered "what is the top speed / battery / warranty of the X" with the generic
   discovery question, because nothing routed a *named product plus a fact keyword* to the
   catalogue. Golden QA made it visible immediately (34% → 86% after the routing fix).
2. `WARRANTY_RE` matched `warrant` but not `warranty` (`\bwarrant\b`), so the most common
   phrasing of the most common pre-sale question fell through to the fallback reply.

Still genuinely open:

- **Personas/simulator** (F2) — a real one needs a model to play the customer; a scripted
  one would duplicate `eval/scenarios.py` and pretend to be more than it is.
- **Judge, model comparison, billed cost** (F3, F10) — code paths exist, results are
  `not_run`.
- **Screenshots, hero GIF, live URLs** (G6, G7, H2) — no browser, no deploy account.
- **Calibration plot** (D7) — metrics are there; the plot is not.
- **Plans/accessories prices** are in the catalogue but no tool exposes them, so 5 of the 7
  golden-QA misses are "how much is the extended warranty" style questions. The fix is one
  tool (`get_plan`) — see `docs/results/golden_qa.md` for the current misses.
- **Repo name** — the brief names `ai-sales-agent-ather`; this repo is
  `CredResolve-Assignment`. Renaming is a GitHub setting, not a code change.
