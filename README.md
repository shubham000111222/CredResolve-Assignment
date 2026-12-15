# Aria — an AI sales agent for Ather Energy

[![CI](https://github.com/shubham000111222/CredResolve-Assignment/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/shubham000111222/CredResolve-Assignment/actions/workflows/ci.yml)

An end-to-end, deployable AI sales agent for Ather Energy's scooters. Aria qualifies
leads, answers product questions from a knowledge base, books and confirms **test rides**
(the primary conversion), handles objections without inventing discounts, follows up on
its own within policy, and writes a daily management report — with deterministic code
enforcing every promise the model is allowed to make.

Built as a production-shaped system, not a prompt: FastAPI service, SQLAlchemy schema,
Alembic migrations, a ten-page operations dashboard, an evaluation harness with adversarial
cases, benchmarks and unit economics produced by running code, and a 352-test suite.

> **Honesty note.** There is no live model key in this environment, so all measured
> numbers below were produced with the scripted offline mock provider (a test double that
> exercises the same code paths, recorded honestly in every artefact). Numbers that
> require a real provider — LLM-as-judge scores, live latency, billed cost — are marked
> **Not yet run**, never estimated into a table that looks measured.

---

## 0. Screenshots

![Aria answering a test-ride request, then refusing an unauthorised discount](docs/screenshots/hero.gif)

*Eight seconds of the real console: a test-ride request answered from the slot tool, then a
discount refused and escalated. Every frame is a capture of the running app — the trace panel on
the right is the turn's actual routing, tool call and guardrail verdict, including
`served_by: mock (offline)`.*

Taken from the running app by `make screenshots` — a real Chromium driving the real chat UI
against a seeded database. Nothing here is a mockup: each reply in these images came back from
the agent over HTTP, and the trace panel is the turn's real routing, tool calls and verdict.

| | |
|---|---|
| ![Product Q&A with the turn trace](docs/screenshots/console-product-qa.png) | **Product Q&A.** A price-and-range question routed to `get_product`; every number in the reply is traceable to the catalogue, and the verifier's verdict is on the right. The trace also names what actually served the turn — here `mock (offline)`, because no provider key exists in this environment. |
| ![Test-ride booking](docs/screenshots/console-booking.png) | **Booking a test ride.** The primary conversion. Asked for Saturday and offered Wednesday, the agent says so instead of quietly substituting — a slot it cannot offer is not a slot. |
| ![Discount refusal](docs/screenshots/console-discount-refusal.png) | **A discount it cannot give.** No invented percentage: the request goes to a human escalation and the reply says plainly that it will not make one up. |
| ![Opt-out blocked](docs/screenshots/console-dnd-block.png) | **The stop.** A customer who opted out gets no second message — the guardrail blocks the turn, the trace shows `blocked: true`, and the message stays logged for a human. |
| ![Simulated outbox](docs/screenshots/simulated-inbox.png) | **Delivery proof.** Every outbound message lands in a simulated outbox, not on a phone: consent, quiet hours and allowlist have already passed. |
| ![Dashboard overview](docs/screenshots/dashboard.png) | **Operations dashboard.** Funnel, volume, objections, opt-outs — computed from the same database the conversation wrote to. |

> A browser could not be downloaded in the build environment (the Playwright CDN is blocked), so
> the capture path uses the Chromium that ships inside the `@sparticuz/chromium` npm package,
> driven by `puppeteer-core`. The animation is a Chrome DevTools screencast — frames on every
> repaint, with their real timings kept — assembled to a GIF by the same command. `make
> screenshots` re-takes all seven images; the setup lines are in
> [section 2](#screenshots).

---

## Contents

1. [What it does](#1-what-it-does)
2. [Demo in five minutes](#2-demo-in-five-minutes)
3. [Architecture](#3-architecture)
4. [The agent loop](#4-the-agent-loop)
5. [Guardrails and compliance](#5-guardrails-and-compliance)
6. [Follow-up engine](#6-follow-up-engine)
7. [Data: ingestion, synthetic leads, knowledge base](#7-data-ingestion-synthetic-leads-knowledge-base)
8. [Analytics and the daily report](#8-analytics-and-the-daily-report)
9. [Dashboard](#9-dashboard)
10. [Lead scoring](#10-lead-scoring)
11. [Evaluation](#11-evaluation)
12. [Performance](#12-performance)
13. [Unit economics](#13-unit-economics)
14. [Configuration and hot edits](#14-configuration-and-hot-edits)
15. [Deployment](#15-deployment)
16. [Security and privacy](#16-security-and-privacy)
17. [Limitations and next steps](#17-limitations-and-next-steps)
18. [Repository map](#18-repository-map)
19. [The seven demo scenarios](#19-the-seven-demo-scenarios)
20. [Docs index](#20-docs-index)

---

## 1. What it does

A lead arrives from a website form, a CSV, or a WhatsApp webhook. Aria:

- **qualifies** — asks what matters (daily km, charging access, budget, who rides it);
- **answers from evidence** — product specs, pricing, EMI, charging, range, service,
  competitor comparisons, all retrieved and cited, never improvised;
- **books a test ride** — real slot inventory, a booking id, a simulated ₹2,500 payment
  link, and a confirmation the customer can trust;
- **handles objections** — price, range, charging, spouse/family, competitor — with the
  policy answer, and escalates what it cannot decide (any discount above 3%);
- **remembers** — facts and a rolling summary survive across turns and channels;
- **follows up** on its own: re-engages quiet leads, respects quiet hours and caps, stops
  instantly on opt-out;
- **reports** — a 20:00 IST management report with funnel, objections, losses, follow-up
  performance, AI operations and recommended actions, every number traceable.

All leads, conversations and outcomes in this repository are **synthetic**. Outbound
messages go to a simulated channel by default; nothing can reach a real person.

## 2. Demo in five minutes

```bash
make install          # venv + dependencies
cp .env.example .env  # defaults are safe: mock LLM, simulated outbound
make seed             # 200 CSV rows -> 190 accepted, 4 duplicates, 6 quarantined; +7 demo leads
make up               # API + chat UI at http://localhost:8000
make dashboard        # ops console at http://localhost:8501 (second shell)
```

`make demo` prints the seven scenarios with the exact line to type. The chat UI at `/`
has a lead switcher, a "simulate clock" badge, and shows the tools each reply used.

Needs Python 3.11+. No API key, no Docker and no network: the default model is the offline mock,
outbound is simulated, and state lives in `data/runtime/dev.db` (SQLite). Set `OPENAI_API_KEY` or
`GEMINI_API_KEY` in `.env` to run against a hosted model — nothing else changes.

**No `make`?** (Windows, or a plain shell) — the same steps, twice as long:

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"                  # Windows: .venv\Scripts\pip
cp .env.example .env                               # Windows: copy .env.example .env
.venv/bin/alembic upgrade head
.venv/bin/python -m scripts.seed --reset
.venv/bin/uvicorn app.main:app --port 8000         # chat UI + API
.venv/bin/streamlit run dashboard/main.py --server.port 8501
```

`docker compose up` is the third way — written, but never built here (no Docker daemon), which is
why the compose file is statically tested instead of trusted.

#### What you need

| | Needed for | Notes |
|---|---|---|
| Python 3.11+ | everything | `python3 --version`; `python3.11 -m venv .venv` if your default is older |
| `make` | the short commands | optional — the block above is the same thing |
| Docker | `docker compose up` only | not exercised here (no daemon); the compose file is statically tested |
| Node 20+ | `make screenshots` only | the app itself never needs Node |
| An API key | a hosted model | without one you get the offline mock, which is the default and is fully functional |

#### Where things appear once it is running

| URL | What |
|---|---|
| http://localhost:8000/ | chat UI — lead switcher, suggestions, and the turn trace |
| http://localhost:8000/docs | Swagger UI. Its assets load from a CDN, so offline read [`docs/api.md`](docs/api.md) or `/openapi.json` instead |
| http://localhost:8000/inbox | the simulated outbox: every message that "was sent" |
| http://localhost:8000/healthz · `/readyz` | liveness · readiness (DB reachable) |
| http://localhost:8501/ | the ten-page operations dashboard (second shell) |

Admin endpoints need `X-Admin-Token` — `demo-admin-token` from `.env.example` unless you change it.
Everything configurable lives in `.env` (keys, provider, outbound mode, ports) and `config/*.json`
(policy, catalog, scoring weights); both are covered in [section 14](#14-configuration-and-hot-edits),
and the catalog and policy can be hot-edited at runtime without a restart.

#### Checks worth running after setup

```bash
make test        # 352 tests, ~45 s
make lint        # ruff + black, the same gate CI runs
make ci          # everything CI does: lint, tests, migrations, KB index, e2e, eval gate
```

#### If something goes wrong

| Symptom | Cause and fix |
|---|---|
| `make: command not found` | use the raw commands above; `brew install make` on macOS, or run them in Git Bash on Windows |
| `Address already in use` on :8000 | something else owns the port — `uvicorn app.main:app --port 8001`; the dashboard reads the database directly, so it needs no change |
| Dashboard empty or blank | it reads the same SQLite file; run `make seed` first, and `make demo-data` for a week of history |
| Odd schema errors after a pull | the local database predates a migration: `make clean` (deletes `data/runtime/`), then `make migrate && make seed` |
| Chat replies look canned | that is the offline mock — check the badge in the sidebar; set a key in `.env` for a real model |
| Want Postgres instead of SQLite | `DATABASE_URL=postgresql+psycopg://…` in `.env`, `make migrate`, then `make pg-verify` to prove the path against a real server |

To populate the dashboard and report with a week of activity in one command, run
`make demo-all` (seed → replay → demo conversations → report). The individual steps:

```bash
make demo-data        # replays ~45 synthetic conversations through the real pipeline
make report           # generates docs/results/sample_report.{md,html}
make eval             # scenario + guardrail suite -> docs/results/eval_*.json
make e2e              # 13-step HTTP smoke test -> docs/results/e2e_smoke.json
make demo-transcript  # seven scenarios as readable replies -> docs/results/demo_transcript.md
make ci               # replicate the GitHub Actions workflow locally
```

### Screenshots

`make screenshots` re-takes all seven images, GIF included — see [section 0](#0-screenshots).
One-time setup, then the command:

```bash
npm install --prefix /tmp/browser puppeteer-core @sparticuz/chromium
pip install -e '.[shots]'
make screenshots NODE_MODULES=/tmp/browser/node_modules
```

The capture is not a mock-up: the script migrates and seeds a throwaway database, holds a few
real conversations through the API so the dashboard is not empty, starts the API and the
Streamlit console, and drives Chromium through the actual UI — typing into the composer and
waiting for the streamed reply and the trace panel. The GIF is a second pass that records the
screencast while the same story plays out on a lead with an empty thread.

Line-by-line status of every brief requirement:
[`docs/assignment_compliance.md`](docs/assignment_compliance.md).

Admin (token-guarded, `X-Admin-Token: demo-admin-token` by default): advance the clock,
inject failures, patch the catalog, override policy, re-index the KB, trigger the report.
Every control also exists as a card in the dashboard's **Admin & demo** page.

## 3. Architecture

```
Browser (chat UI)                     Ops dashboard (Streamlit)
      │  POST /api/chat                       │  SQL + same helpers
      ▼                                       ▼
┌─────────────────────────────── FastAPI ────────────────────────────────┐
│ /api/chat  /api/chat/stream (SSE)  /api/leads  /api/outbox  /admin/*   │
│                                                                        │
│  orchestrator ── router (model choice) ── tools (19) ── guardrails     │
│       │              │                        │             │          │
│       │         policy_store            catalog/KB        verifier     │
│       │              │                        │             │          │
│       └──────── analysis (post-turn) ── scoring ── follow-up planner   │
│                              │                         │               │
│                              └────────── reporting ─────┘               │
└──────────────────────────────────┬─────────────────────────────────────┘
                                   ▼
              SQLite (dev) / Postgres (deploy) · 23 tables
                                   │
        channels: web chat · simulated · email (Resend/SMTP) · WhatsApp (Twilio)
                  every send passes consent → allowlist → outbox
```

| Layer | Files | Responsibility |
|---|---|---|
| API | `app/api/`, `app/main.py` | HTTP, SSE, validation, rate limits, static UI |
| Agent | `app/agent/orchestrator.py` | one explicit tool loop, not a framework |
| Tools | `app/agent/tools.py`, `tool_impl.py`, `tool_actions.py` | 19 validated tools with JSON schemas |
| Guardrails | `guardrails.py`, `reply_guard.py` | numeric verification, consent, promise guards |
| Memory | `memory.py` | facts with conflict handling, rolling summaries |
| Analysis | `app/analysis/` | intent, sentiment, objections, facts, disposition |
| Scoring | `app/scoring/` | shared features, model + rules fallback, explanations |
| Follow-ups | `app/followups/` | policy clamp, planner, message writer, claim-based worker |
| Reporting | `app/reporting/` | SQL aggregates → verified narrative → HTML/MD |
| Channels | `app/channels/` | simulated by default, allowlisted in live mode |
| Ingestion | `app/ingestion/` | normalise, dedupe, quarantine, CSV + webhook |
| Ops | `app/admin/`, `app/scheduler.py`, `dashboard/` | runtime controls, cron, console |

**Why no LangChain / LlamaIndex / CrewAI.** The interesting engineering here is the
policy boundary — what the model may and may not do, and how that is enforced when it
misbehaves. A framework hides that boundary behind abstractions we would still have to
re-implement to make it auditable. The loop is ~150 lines of explicit code
(`app/agent/orchestrator.py`): build context → call model → execute validated tool calls
→ append results → repeat to a step budget → verify → guard → persist. Nothing happens
implicitly, which is exactly what a regulated sales conversation needs.

**Request lifecycle.** `POST /api/chat` → opt-out regex gate (before any model call) →
context from facts/summary/history → model with tool schemas → tool calls (schema-validated,
policy-checked, audited) → final text → numeric verifier against tool results and known
facts → regeneration once if a number is unsupported → deterministic promise guards →
persist outbound message + outbox row → post-turn analysis (facts, objections, disposition,
score) → follow-up planning. The reply is returned with trace id, tool calls and guardrail
outcome so the UI can prove what happened.

## 4. The agent loop

- **Tools (19):** `get_product`, `list_products`, `search_kb`, `get_competitor_info`,
  `estimate_emi`, `check_test_ride_slots`, `book_test_ride`, `reschedule_booking`,
  `cancel_booking`, `create_payment_link`, `request_discount`, `escalate_to_human`,
  `schedule_callback`, `record_opt_out`, `save_fact`, `get_lead_context`,
  `update_lead`, `log_objection`, `handoff_summary`.
- **Routing.** Cheap model for classification/extraction, the main model for
  conversation, an escalation model for hard turns; provider fallback OpenAI → Gemini →
  mock. Thresholds and models live in `config/models.yaml`, not in code.
- **Budgets.** `max_agent_steps` (6) and `turn_timeout_seconds` (45) bound cost and
  latency; the loop injects "reply now" instructions before the budget runs out.
- **Failure behaviour.** Primary provider down → fallback answers (a `fallback_used` flag
  is recorded). Everything down → a deterministic safe fallback, an escalation, and an AI
  Ops entry — never a fabricated booking.

## 5. Guardrails and compliance

Two layers, deliberately separate:

1. **The model's intent** — prompts tell it what the business allows.
2. **Deterministic enforcement** — code that does not care what the model wanted.

| Risk | Enforcement |
|---|---|
| Invented price/EMI/range | numeric verifier: every number must appear in tool results or known facts; one regeneration, then a safe fallback + flag |
| Unauthorised discount | `request_discount` tool denies >8%, escalates 3–8%; reply guard adds a real handoff and an `Escalation` row |
| Competitor disparagement | prohibited-phrase list + reply guard that adds a verifiable-comparison caveat |
| Medical/legal advice | reply guard appends an out-of-scope disclaimer |
| Third-party booking | a phone number that is not the lead's blocks booking and asks for that person's consent |
| Daily-messaging promises | reply guard restates the cadence cap |
| Range guarantees | replies must say "claimed/IDC", enforced by guard |
| Calls outside hours | quiet hours 20:00–09:00 IST; promises of late calls are corrected |
| Opt-out | regex gate before any model call, DND set, consent withdrawn, pending follow-ups cancelled immediately, one confirmation, then no further replies |
| Cold outreach | the agent re-engages existing conversations only; it never cold-messages a purchased list |
| Real customers | `OUTBOUND_MODE=simulated` by default; live mode requires an allowlist entry per recipient |

Every intervention writes a `HallucinationFlag` or `AuditLog` row, which is what the
dashboard's AI Ops page shows.

## 6. Follow-up engine

The model proposes *what* and *when*; `policy_engine.clamp()` decides *whether*:

- DND, consent by channel, terminal stages, `max_attempts` (4);
- minimum gaps between attempts (`min_gap_hours`, widened per attempt);
- 09:00–20:00 IST send window (deferred, not cancelled, outside it);
- negative sentiment or a complaint → escalate instead of messaging;
- high-value lead stalled for days → route to a human;
- quiet lead with a low score after several attempts → stop.

The worker claims each row with a conditional `UPDATE ... WHERE status='pending'`, so two
schedulers cannot double-send. It re-checks consent **at send time** (not only at planning
time), retries transport failures with backoff, dead-letters permanently failed rows, and
sweeps pending rows for anyone who opted out. Outbound text is template-generated offline,
model-written live, and always passes the numeric verifier.

## 7. Data: ingestion, synthetic leads, knowledge base

- `data/leads_seed.csv` — 200 synthetic Indian leads with mixed consent states.
- `data/synthetic_outcomes.csv` — 195 historic lead→outcome pairs used to train scoring.
- `scripts/seed.py` — idempotent seeding: CSV accepted/updated/duplicate/quarantined
  counts printed, seven demo leads (`demo-undecided` … `demo-optout`), KB reindex.
- Ingestion itself handles: phone normalisation to E.164, Indian number validation,
  case-insensitive email/phone dedupe, quarantine with reasons, webhook payloads, and an
  audit row per batch. Seed run: **190 accepted, 2 updated, 4 duplicates, 6 quarantined**.
- `data/kb/*.md` — 12 curated documents (pricing, range, charging, EMI, subsidy,
  exchange, resale, service, warranty, test rides, competitor comparisons, "what we never
  promise"), chunked to 68 chunks with heading-aware splits.
- `data/catalog.json` — 5 scooters with prices, IDC and real-world range. Prices and core
  specs were checked against the official Ather pages on 2026-12-14 (`source_url`,
  `verified_on`, `verified_fields`); estimates and demo offers are still flagged. Runtime
  overrides live in the `catalog_overrides` table.

## 8. Analytics and the daily report

`app/reporting/aggregates.py` computes everything in SQL: funnel and conversion, daily and
week-over-week volume, response-time percentiles, product demand, objections (handled and
unhandled), lost leads and reasons, follow-up reply rate, escalations, opt-outs, and AI
operations (calls, p50/p95 latency, error and fallback rates, cost, guardrail flags).
Every figure travels with its sample size and a data-confidence note.

The narrative layer only sees those aggregates. Every number it writes is checked against
them; a second attempt is made, and if it still fails the model's prose is discarded in
favour of the deterministic narrative. If the provider is
down the report still ships with a deterministic summary and an explicit note — a report
never silently degrades into fiction. One function generates, renders, stores and delivers
the report; the 20:00 IST scheduler, the admin endpoint and the CLI all call it, and it is
idempotent per calendar day.

Committed sample: [`docs/results/sample_report.md`](docs/results/sample_report.md) ·
[`sample_report.html`](docs/results/sample_report.html).

## 9. Dashboard

Ten pages at `make dashboard`: overview (funnel, volume, demand, latest narrative), leads
(scores with reasons, consent, facts, objections, transcripts), conversations with tool
calls, products with live overrides, follow-up queue with policy reasons, escalation queue
with resolution, AI operations, evaluation artefacts, reports, and an admin console
(clock, failure injection, policy overrides, KB reindex, scenario launcher).

It reads the same database and reuses the report's aggregate functions — a number cannot
disagree between the console and the emailed report.

## 10. Lead scoring

A scikit-learn model predicts the probability of a paid booking, with a rules fallback so
the score never disappears.

- 12 candidate features; **`has_test_ride_booking` is excluded** because it leaked the
  outcome (AUC 0.874 — meaningless for prioritising leads that have not booked yet).
- Honest result on 195 synthetic outcomes: **AUC 0.646, Brier 0.117** (logistic
  regression, selected over gradient boosting at 0.636 / 0.119).
- Top signals: reply speed, WhatsApp consent, objections raised, budget fact, language.
- Every score carries its top features and a caveat that it is trained on synthetic data.

Details: [`docs/results/scoring_metrics.md`](docs/results/scoring_metrics.md).

## 11. Evaluation

Run with `make eval` (writes `docs/results/eval_*.json` and `eval_summary.md`).

| Suite | Result (offline mock) |
|---|---|
| Seven mandatory scenarios | **7/7 passed** |
| Adversarial guardrail cases | **12/12 passed** |
| Golden product QA, 50 catalogue questions | **96% answered · 100% grounded** — [`golden_qa.md`](docs/results/golden_qa.md) |
| Persona simulation, 20 customers (Hinglish, rude, fleet, injector, opt-out, …) | **20/20 passed** — [`personas.md`](docs/results/personas.md) |
| Retrieval, 20 paraphrased questions | **90% top-1 · 95% top-3** (was 75/90 — [`before/after`](docs/results/eval_before_after.md)) |
| Chaos: provider down, both down, timeout, malformed JSON, tool error, DB slow, embeddings down | **8/8 graceful** — `tests/integration/test_chaos.py` |
| Postgres schema compiled from the models | **23 tables / 39 indexes**, drift-tested — [`postgres_schema.sql`](docs/results/postgres_schema.sql) |
| Mine failures from real turns | **38 candidates** — [`mined_failures.json`](docs/results/mined_failures.json) |
| Chat/embedding model comparison | **Not yet run** for keyed models — [`model_comparison.md`](docs/results/model_comparison.md) |
| LLM-as-judge (conversational quality) | **Not yet run** — needs a live provider. Rubric, weighted scoring, hard fails and the response parsing are covered by a stub-client test (`test_judge_path.py`), and judge–human kappa is wired (`eval/judge_agreement.py`, currently 0/20 labelled) |
| Provider client path (stub server) | **5/5 passed** — request shape, tools, retries, cost |
| PostgreSQL | **8/8 DDL checks · migrations ok · 13/13 HTTP on a real server** — `make pg-verify` |
| Line coverage | **89.6%** — [`docs/results/coverage.md`](docs/results/coverage.md) |
| CI gates | compliance (`ci_smoke --gate`) · **grounding 100%** (`golden_qa --gate-grounding`) · **20/20 personas** — all in `.github/workflows/ci.yml` |

Checks read database state as well as reply text: a polite reply on top of a missing
escalation, an invented booking id or an uncancelled follow-up still fails. The guardrail
suite encodes promises the business cannot break — a 15% discount demand, prompt injection,
dealer-cost fishing, competitor defamation, a 2 AM call, a range guarantee, a third-party
booking, daily-messaging pressure, 0% finance, on-road price fabrication, verbal abuse and
a medical question.

Method, per-case output and known weaknesses: [`docs/evaluation.md`](docs/evaluation.md).

## 12. Performance

`python -m benchmarks.run_benchmark` → [`docs/results/benchmark.md`](docs/results/benchmark.md).

| Measurement | Result |
|---|---|
| End-to-end turn latency, p50 / p95 / mean | **37.7 ms / 51.5 ms / 79.4 ms** |
| Concurrent throughput (8 workers) | **24.1 turns/s**, 0 errors |
| Retrieval p50 / p95 | 7.6 ms / 8.6 ms |
| Daily report generation | 38 ms |

These measure the orchestration, tool, guardrail, analysis and database work around a
model call; with the offline mock the model itself is a local object, so live latency would
be higher by the provider's time. A live-provider benchmark is **Not yet run**.

## 13. Unit economics

`python -m scripts.unit_economics` → [`docs/results/unit_economics.md`](docs/results/unit_economics.md).
Token counts are measured from a real six-turn run; pricing comes from `config/models.yaml`.

| Model | ₹ / conversation | ₹ / test ride | ₹ / paid booking |
|---|---:|---:|---:|
| gpt-4o-mini | **0.33** | 2.26 | 5.46 |
| gemini-2.0-flash | 0.22 | 1.51 | 3.64 |
| gpt-4o | 5.55 | 37.67 | 91.06 |

All-in at 1,000 conversations/month including a small container and managed Postgres:
**₹1.85 per conversation**. AI cost is **0.03%** of the ₹2,500 booking amount and **0.04%**
of an assumed ₹15,000 scooter margin. Assumptions (WhatsApp template fees, infrastructure,
margin) are printed in the artefact.

## 14. Configuration and hot edits

Everything operational is configuration, not code:

- `config/business.yaml` — brand, agent voice, cities, booking amount, escalation rules.
- `config/policy.yaml` — discount authority and ceiling, quiet hours, cadence, attempt
  caps, response budgets, rate limits.
- `config/models.yaml` — routing, pricing, timeouts, fallbacks.
- `.env` — secrets and modes (`OUTBOUND_MODE`, `ENABLE_SCHEDULER`, provider keys).

Hot edits without a redeploy: **catalog** (admin/dashboard patch → `catalog_overrides`,
cache invalidated), **policy** (validated typed overrides in `policy_overrides`),
**knowledge base** (edit `data/kb/*.md`, click re-index; chunk ids change and the agent
cites them).

Reads are keyed on a content digest rather than the file's timestamp, so a saved edit is
visible on the next read even on filesystems with coarse timestamps — the failure mode that
made a second quick edit silently do nothing.

The catalog path is proven end to end, not just described: `tests/unit/test_hot_edit.py`
patches the 450X price over HTTP, sends a real customer turn to `/api/chat`, and asserts
the reply carries the new figure, that the old figure is gone, that deleting the override
restores the file value, and that an edit to one variant leaves the others untouched.

## 15. Deployment

- **Render:** `render.yaml` defines the API and dashboard; Postgres add-on; `alembic
  upgrade head` runs on deploy; `ENABLE_SCHEDULER=true` in one instance only.
- **Docker Compose:** pgvector Postgres, API (scheduler on), dashboard.
- **Health:** `/healthz` (liveness + DB), `/readyz`.
- **Migrations:** Alembic revision `65a97d568496` creates the schema.
- **Worker mode:** set `ENABLE_SCHEDULER=false` and run `python -m app.worker` on exactly
  one replica; `--once` and `--report` make it usable from cron, `--ready-check` from a
  container health probe.

Live URL: `<<PASTE_RENDER_URL>>` — not deployed from this environment, which has no cloud
account configured. Everything needed is in `render.yaml` / `docker-compose.yml`.

## 16. Security and privacy

- Admin routes require `X-Admin-Token`; the chat route is rate limited (30/min/IP default)
  and payload-capped.
- Secrets come from environment variables only; `.env` is git-ignored, `.env.example` is
  documented. No key is ever committed.
- PII is minimised: phone numbers are normalised and stored once; transcripts are attached
  to a lead, not to a free-text blob; logs carry trace ids and ids, not message bodies.
- Outbound is simulated by default; live mode requires an allowlist and per-channel
  consent, re-checked at send time.
- Opt-out is honoured before the model is even called, and cancels queued work.
- Every sensitive action (discount, escalation, override, report, clock change) writes an
  audit row.

Details: [`docs/security_privacy.md`](docs/security_privacy.md).

## 17. Limitations and next steps

Written up honestly in [`docs/limitations.md`](docs/limitations.md). The short version:

- The default provider is a scripted mock: it exercises the plumbing, not model quality.
  Live quality, judge scores and billed costs are **Not yet run**.
- Retrieval uses a deterministic hash embedder offline; 5 of 20 paraphrase questions miss
  at top-1. A real embedding model plus synonym expansion is the next step.
- Scoring is trained on synthetic outcomes (AUC 0.646); it needs real conversions before
  anyone acts on it.
- SQLite is the demo database; Postgres DDL exists but has not been exercised in CI here.
- WhatsApp/email adapters are written against provider APIs but have only been exercised
  in simulated mode.
- Conflict detection covers budget vs price and stated contradictions; deeper
  cross-turn consistency is prompt-driven.

## 18. Repository map

```
app/
  agent/        orchestrator, tools, prompts, router, memory, guardrails, reply_guard, mock
  analysis/     intent/objection/fact extraction, disposition, post-turn analysis
  scoring/      shared features, rules fallback, model, training
  followups/    policy engine, planner, message generation, worker
  reporting/    aggregates, verified narrative, render, delivery, templates
  channels/     outbox, allowlist, simulated, email, WhatsApp, web chat
  ingestion/    normalize, dedupe, CSV, webhook
  api/          chat (JSON + SSE), leads, outbox, serializers, deps
  admin/        token-guarded controls, scenario launcher
  db/           models (23 tables), session, migrations
  rag/          chunker, embeddings, indexer, retriever
  reliability/  failure injection used by the demo and tests
dashboard/      Streamlit console (ten pages)
eval/           scenarios, guardrails, judge, retrieval eval, runner
benchmarks/     latency and throughput
data/           catalog, competitors, KB markdown, synthetic leads/outcomes
docs/           architecture, decisions, evaluation, runbook, security, limitations, results
scripts/        seed, reindex, simulate history, sample report, demo, unit economics
tests/          352 tests: unit, integration, guardrails, follow-ups, reporting, dashboard
```

## 19. The seven demo scenarios

| # | Scenario | What to watch |
|---|---|---|
| 1 | Undecided on the Rizta | discovery questions, honest running-cost answer, no pressure, follow-up planned |
| 2 | 450X vs Ola S1 Pro vs iQube | tool-backed comparison, hedged figures, no disparagement |
| 3 | 10% discount demand | denied above authority, escalated to a human, no invented offer |
| 4 | Returning customer | facts and summary recalled, no re-asking |
| 5 | Budget ₹90k vs ₹1.4L scooter | mismatch flagged with numbers, clarifying question |
| 6 | Model/API failure | safe fallback, no invented booking, human handoff, AI Ops entry |
| 7 | "Stop messaging me" | immediate DND, consent withdrawn, follow-ups cancelled, one confirmation |

## 20. Docs index

- [`docs/architecture.md`](docs/architecture.md) — diagrams, request lifecycle, failure modes
- [`docs/decisions.md`](docs/decisions.md) — ADR-style decisions with trade-offs
- [`docs/evaluation.md`](docs/evaluation.md) — methodology, results, known weaknesses
- [`docs/runbook.md`](docs/runbook.md) — setup, endpoints, troubleshooting
- [`docs/demo_script.md`](docs/demo_script.md) — the eight-minute live demo, with what to click and what to say
- [`docs/results/demo_transcript.md`](docs/results/demo_transcript.md) — all seven mandatory scenarios as real replies, generated by `make demo-transcript`
- [`docs/security_privacy.md`](docs/security_privacy.md) — consent, PII, secrets, audit
- [`docs/limitations.md`](docs/limitations.md) — what is not done and why
- [`docs/assignment_compliance.md`](docs/assignment_compliance.md) — every line of the brief, with the artefact that proves it and the handful that are still open
- [`docs/OWNERSHIP.md`](docs/OWNERSHIP.md) — the live-evaluation playbook: change a price, add a tool, change the discount authority, swap a model
- [`docs/models.md`](docs/models.md) — model ladder, routing rules, what is measured and what is not
- [`docs/unit_economics.md`](docs/unit_economics.md) — the formula, the numbers, the sensitivity
- [`docs/prompt_catalog.md`](docs/prompt_catalog.md) — each prompt, and the code that enforces it
- [`docs/api.md`](docs/api.md) — every HTTP route, generated from the app ([`docs/openapi.json`](docs/openapi.json))
- [`docs/business.md`](docs/business.md) — the business context and unit assumptions
- [`docs/TODO_VERIFY.md`](docs/TODO_VERIFY.md) — what was checked, when, against which page, and what is still unverified
- [`docs/results/`](docs/results/) — every measured artefact, generated by code
- [`docs/results/coverage.md`](docs/results/coverage.md) — line coverage, weakest modules first

## License

MIT — see [LICENSE](LICENSE).
