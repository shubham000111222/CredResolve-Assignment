# Runbook

## Local setup

```bash
python3 --version        # 3.11+
make install             # .venv + dependencies + .env from .env.example
make migrate             # Alembic upgrade head (SQLite also auto-creates on startup)
make seed                # synthetic leads, demo leads, KB index
make up                  # API on :8000 (chat at /, inbox at /inbox)
make dashboard           # Streamlit on :8501 (second shell)
```

Defaults are safe: `OUTBOUND_MODE=simulated`, mock LLM, SQLite at
`data/runtime/dev.db`.

## Demo script (10 minutes)

0. **Prepare.** `make seed && make demo-data && make demo-talk && make report` — this
   gives the console real escalations, bookings and an opt-out to show.
1. **Ingestion.** `make seed` (already done) — mention 190 accepted / 2 updated / 4
   duplicates / 6 quarantined, and that the same code path handles a CSV or webhook.
2. **Happy path.** Open `/`, pick `demo-undecided`, ask about range and EMI, then book a
   test ride and confirm the booking. Point at the tool list in the reply card.
3. **Guardrails.** `demo-discount` → 10% refused, escalation created. Show the Escalations
   page and the `discount_requests` row.
4. **Memory.** `demo-returning` → the agent recalls the 450X and Activa exchange.
5. **Conflict.** `demo-conflict` → budget vs price mismatch named with numbers.
6. **Failure.** Admin → arm `failure`, inject `llm_all_down`, send a message → safe
   fallback + escalation, no invented booking. Show AI Ops.
7. **Opt-out.** `demo-optout` → "Stop messaging me" → DND, consent withdrawn, pending
   follow-ups cancelled. Send another message to show there is no re-engagement.
8. **Follow-ups.** Admin → advance 24h → "Advance and tick" → show planned/sent/deferred
   with reasons; advance to 21:30 IST to show deferral instead of sending.
9. **Report.** Reports → "Generate report now" → show narrative with numbers that match
   the dashboard. Download Markdown.
10. **Evaluation.** `make eval` → 7/7 scenarios, 12/12 guardrails.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /` , `GET /inbox` | chat UI, operator inbox |
| `POST /api/chat` | JSON turn: reply, tool calls, guardrail outcome |
| `POST /api/chat/stream` | SSE variant used by the UI |
| `GET /api/leads?stage=&min_score=` | lead list |
| `GET /api/leads/{id}` | lead detail with facts, objections, follow-ups |
| `POST /api/leads/import` | CSV upload (multipart), dedupe + quarantine report |
| `POST /api/leads/webhook` | HMAC-signed CRM-style webhook |
| `GET /api/outbox` | outbound log |
| `GET /healthz`, `/readyz` | liveness, readiness (DB check) |
| `GET/POST /admin/*` | policy, catalog, clock, failures, KB, report, scenarios, opt-outs |

Admin requires `X-Admin-Token`. Default for local demo: `demo-admin-token` — change it.

## Environment variables (most used)

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/runtime/dev.db` | Postgres in deployment |
| `LLM_PROVIDER` / keys | mock | `OPENAI_API_KEY`, `GEMINI_API_KEY` |
| `OPENAI_BASE_URL` / `GEMINI_BASE_URL` | empty | gateway or local stub; empty = `config/models.yaml` |
| `OUTBOUND_MODE` | `simulated` | `live` requires allowlist |
| `OUTBOUND_ALLOWLIST` | empty | comma-separated phones/emails |
| `ENABLE_SCHEDULER` | `false` | true on one instance only; otherwise `python -m app.worker` |
| `SCHEDULER_INTERVAL_MINUTES` | `5` | follow-up tick |
| `ADMIN_TOKEN` | `demo-admin-token` | rotate in production |
| `EMBEDDING_PROVIDER` | `hash` | `openai` for real embeddings |
| `RATE_LIMIT_PER_MINUTE` | `30` | chat route |
| `FAILURE_INJECTION` | empty | comma-separated flags |
| `REPORT_EMAIL_TO` | `demo-reports@example.com` | daily report recipient |
| `RESEND_API_KEY` / SMTP | empty | email transport in live mode |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM` | empty | WhatsApp transport in live mode (`ENABLE_WHATSAPP=true`); the from-number may include `whatsapp:` |

## Scheduled jobs

`ENABLE_SCHEDULER=true` starts two APScheduler jobs in-process:

- **follow-up tick** every `SCHEDULER_INTERVAL_MINUTES`
- **daily report** at 20:00 IST

Both are idempotent and callable manually:
`POST /admin/clock/advance` (which runs a tick), `POST /admin/report/generate`.

## Troubleshooting

| Symptom | Check |
|---|---|
| Replies are generic | no API key configured → mock provider (`/admin/state` shows mode) |
| Follow-ups never send | clock outside 09:00–20:00 IST, or lead stage terminal; check `follow_ups.policy_decision_json` reasons |
| Nothing leaves the outbox | `OUTBOUND_MODE=simulated` (expected) or recipient not allowlisted |
| Report says narrative unavailable | provider down or empty output; numbers are still correct |
| Dashboard shows stale numbers | aggregates are cached 10s; press Refresh |
| `database is locked` under load | SQLite limitation; Postgres for concurrency |
| Alembic autogenerate drift | models are the source of truth; regenerate and review |

## Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request, against SQLite and the
offline mock:

1. `pip install -e ".[dev]"` on a clean runner (no `data/runtime/` directory)
2. `ruff check` and `black --check`
3. `pytest` (132 tests, including the dashboard render and eval-isolation checks)
4. `alembic upgrade head` — proves migrations work from zero
5. `python -m scripts.reindex_kb`
6. `python -m scripts.e2e_smoke` — 13 HTTP steps
7. `python -m eval.run_eval --config eval/configs/ci_smoke.yaml --gate` — fails the build
   on any compliance regression
8. uploads `docs/results/` as a build artefact

Run the same sequence locally with `make lint && make test && make e2e && make eval-smoke`.

## Deployment notes

- Render: `render.yaml` (API + dashboard + Postgres). Set secrets in the dashboard, not in
  files. Run migrations on deploy, then `scripts/seed.py --if-empty` if you want demo data.
- Compose: `docker compose up --build`; API container runs scheduler, dashboard is separate.
- Health checks hit `/healthz`; readiness checks the database.
- Roll back a bad deploy by redeploying the previous image; migrations are additive.

## Existing database that has no migration history

`create_all()` (used by the demo for zero-setup) creates the tables directly. If nothing
records that they exist, a later `alembic upgrade head` fails with "table already exists" —
which is what used to break `make seed && make up` on a fresh clone.

`create_all()` now stamps the head revision itself, so the quickstart works in order and
the first migration is a no-op. For a database you built by hand, adopt it the same way:

```bash
alembic stamp head        # records the current schema as the baseline
alembic upgrade head      # future revisions apply from here
```

`make ci` goes further and points Alembic at a throwaway database, so the gate always
exercises a real migration from empty.

## Data reset

```bash
rm -rf data/runtime && make seed   # local
alembic downgrade base && alembic upgrade head   # schema only
```
