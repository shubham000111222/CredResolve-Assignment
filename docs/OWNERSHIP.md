# Ownership playbook

Everything below is something an evaluator can ask for live, with the exact file to open,
the change to make, and the command that proves it took effect. Nothing here requires a
restart unless it says so — this was built to be poked at.

Tested path for every section: `make up` (API on :8000), `make dashboard` (:8501), seeded DB.

---

## 1. Change a price

**Live, no restart, no file edit** — admin API or the dashboard's *Admin & demo* page:

```bash
curl -X PATCH localhost:8000/admin/catalog/ather-450x \
  -H "X-Admin-Token: demo-admin-token" -H "Content-Type: application/json" \
  -d '{"price_ex_showroom": 139999}'
# then ask the chat UI: "What does the 450X cost?"
```

Override lives in `catalog_overrides` and is merged on read (`app/catalog.py`). The reply
must change, and the audit log must gain a row.

**Permanently** — edit `data/catalog.json` (`products[].price_ex_showroom`). Reads are keyed
on a content digest, so a saved edit is visible on the *next* request with no restart
(ADR-015 / PR #6 fixed a cache that missed this).

Both paths are covered by `tests/unit/test_hot_edit.py`.

## 2. Add a product

1. Append an object to `products` in `data/catalog.json` — `id`, `name`, `segment`,
   `price_ex_showroom`, `battery_kwh`, `range_claimed_km`, `top_speed_kmph`,
   `charging`, `features`, `ideal_customer`, `warranty`, `finance`, `source_url`,
   `snapshot_date`, `verified`.
2. Restart only the retrieval index: `make index` (idempotent, re-chunks `data/kb/*.md`).
3. Ask "what scooters do you have?" — `list_products` reads the file, so it appears.

Nothing else to touch: no enum, no migration. `get_product`/`compare_products` are generic.

## 3. Change the discount authority

`config/policy.yaml` → `discount.max_pct_agent` (agent's own authority) and
`discount.hard_ceiling_pct` (even a human needs a policy change above this).

- Restart-free path: `POST /admin/policy` with `{"discount": {"max_pct_agent": 5}}`, or the
  policy editor in the dashboard. Overrides land in `policy_overrides`.
- Proof: ask for 4% — approved, no escalation. Raise `max_pct_agent` to 2 and the same
  request becomes `escalated` with a `discount_requests` row and an escalation.
- The clamp is `app/agent/guardrails.py:check_discount`; the reply cannot override it.

## 4. Add a tool

Four places, in this order:

1. `app/agent/schemas.py` — a pydantic `…Args` model (this *is* the JSON schema the model sees).
2. `app/agent/tool_actions.py` (writes) or `tool_impl.py` (reads) — a handler taking
   `(ctx: ToolContext, args: …Args) -> dict`; raise `ToolError(code, message)` for expected
   failures, never return prose.
3. `app/agent/tools.py` — one `ToolSpec("name", "description the model reads", Args, handler)`
   in `SPECS`.
4. `tests/unit/test_tool_actions.py` — a handler test.

`execute_tool` gives you validation, failure injection, `tool_calls` logging and a uniform
`{ok, tool, data, error}` envelope for free. If the tool sends a message, route it through
`app/channels/outbox.queue`, never a direct send.

## 5. Add a channel

1. `app/channels/<name>.py` — implement the `ChannelAdapter` protocol (`app/channels/base.py`),
   `send(db, row) -> SendResult`.
2. `app/channels/router.py` — add it to `_ADAPTERS` and to `_consent()`.
3. `config/policy.yaml` → `channels.<name>: {enabled: true, requires_consent: <what>}`.
4. `.env.example` + `app/settings.py` for credentials; `tests/unit/test_channels.py` for the
   transport, including the missing-credential path.

The DND check, consent check and allowlist are in the router, so a new adapter cannot skip
them by accident.

## 6. Add an objection category

`app/analysis/taxonomies.py` → `OBJECTION_CATEGORIES`, plus a phrase pattern in
`app/analysis/heuristics.py`. Then `make eval` and check the *lost sales* page: categories
are counted from `objections` rows, so the dashboard and report pick it up with no further
change. Add a matching KB section in `data/kb/objection-handling-guidelines.md` and `make index`.

## 7. Change the follow-up cadence

`config/policy.yaml` → `followups.max_attempts` and `followups.min_gap_hours`
(gap before attempt N+1), `send_window` for the quiet window.

Prove it live: admin `POST /admin/clock/advance {"hours": 48}`, then
`python -m app.worker --once` — or let the scheduler tick. `policy_decision_json` on each
`followups` row records why it fired or was deferred, so "why didn't it send?" is answerable.

Hard stops (`stop_on: [opt_out, booking_confirmed, …]`) are checked in the policy engine,
not by the planner model.

## 8. Add a section to the daily report

1. `app/reporting/aggregates.py` → compute it in `collect()` (SQL only, no LLM).
2. `app/reporting/render.py` → add it to the markdown and HTML templates.
3. If the narrative should mention it, add the key to `_aggregates_for_prompt()` in
   `app/reporting/insights.py` — otherwise the model cannot cite it, and the verifier will
   strip any number it invents.

Then `make report`. The scheduler, the admin button and the CLI call the same function.

## 9. Swap the model or provider

`config/models.yaml` — per-purpose `primary` / `fallback` / `escalate`, timeouts, and prices
per 1M tokens (used for `llm_calls.cost_inr`). Keys come from `.env` only.

Any OpenAI-compatible endpoint works: change `base_url` and `api_key_env`. To force an
escalation for a demo, set `router.escalate_when.always_for: ["chat"]` and watch
`router_decisions` in the logs.

After changing models, re-run: `make eval`, `make benchmark`, then
`python -m scripts.unit_economics` — the cost table is derived from `llm_calls`, so it
follows the config rather than a hard-coded number.

## 10. Advance time, or break something on purpose

| What | How |
|---|---|
| Advance the clock (fire follow-ups) | `POST /admin/clock/advance {"hours": 48}` or the dashboard card |
| Reset to real time | `POST /admin/clock/reset` |
| Clear every flag | `POST /admin/failures/clear` |
| Provider down | `POST /admin/failures {"flag": "provider_down", "on": true}` |
| Malformed model JSON | `flag: malformed_json` |
| Tool failure | `flag: tool_error` |
| Embedding API down (retrieval must fall back to keyword) | `flag: embedding_down` |
| Slow DB | `flag: db_slow` |

Flags live in `app/reliability/inject.py`, are per-process (the admin routes audit every
toggle), and every effect is visible in **AI Ops** on the dashboard and in
`hallucination_flags` / `tool_calls` / `llm_calls`.

## 11. Where the guardrails are enforced

| Promise | Code | Test |
|---|---|---|
| Opt-out is absolute | `app/agent/guardrails.py:detect_opt_out`, checked before the model runs | `tests/unit/test_optout.py` |
| Consent + quiet hours | `channels/router.py`, `policy_engine.py` | `tests/unit/test_channels.py`, `test_followups.py` |
| Discount authority | `guardrails.check_discount` | `tests/unit/test_tool_actions.py` |
| No invented numbers | `guardrails.verify_numbers` + `reply_guard.py` | `tests/unit/test_reply_guard.py` |
| No real customer contacted | `channels/allowlist.py`, `OUTBOUND_MODE=simulated` default | `tests/unit/test_channels.py` |

If a live change appears to "work" but bypasses one of these, that is a bug in the change,
not a feature — every path to a customer goes through the router.

## 12. If something looks wrong

```bash
make test                 # 287 tests
make coverage             # weakest modules first
make eval && make e2e     # scenarios, guardrails, HTTP smoke
python -m app.worker --ready-check   # DB + policy load
docs/runbook.md           # troubleshooting table
docs/results/coverage.md  # what is least covered
```
