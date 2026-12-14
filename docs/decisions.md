# Decisions

ADR-style. Each entry records the decision, the alternatives considered, and the
consequence we accept. Dates are when the decision was taken during the build.

---

## ADR-001 — A thin explicit agent loop instead of an orchestration framework

**Context.** LangChain/LlamaIndex/CrewAI were excluded by the brief, but the reason matters
more than the rule: the hard part of a sales agent is the policy boundary.

**Decision.** ~150 lines in `app/agent/orchestrator.py`: build context, call the model with
tool schemas, validate and execute tool calls, append results, stop at a step/time budget,
verify, guard, persist. Prompts in `prompts.py`, tools in `tools.py`/`tool_impl.py`.

**Consequence.** Every step is inspectable and testable; there is no hidden retry or
memory behaviour. We pay for that with more explicit plumbing (about 600 lines across the
agent package) that a framework would have provided.

---

## ADR-002 — SQLite for the demo, Postgres for deployment

**Context.** The evaluation environment has no Docker or Postgres. A zero-setup demo is
worth more than a database that impresses on paper but cannot start.

**Decision.** SQLAlchemy models use portable types (JSON, tz-aware datetimes); SQLite is
the default URL; `render.yaml` and Compose provide Postgres; Alembic is the schema source
of truth.

**Consequence.** Two datetime hazards: SQLite drops tzinfo (solved with `as_utc()` at
boundaries) and JSON columns are text (fine for our payloads). Postgres DDL exists and is
used in deployment, but has not been exercised in CI in this environment.

---

## ADR-003 — The offline mock is a first-class provider, and is labelled everywhere

**Context.** No API key is available here, and `api.openai.com` is unreachable. The system
still has to be demoable and measurable.

**Decision.** `MockProvider` is a scripted policy double with the same interface as the
real providers. It is selected automatically when no key exists. Every artefact records
`provider: offline-mock`; the README marks live-quality metrics as *Not yet run*.

**Consequence.** We can demonstrate workflows, guardrails, follow-ups, reporting and
economics honestly. We cannot claim model quality. The mock is intentionally deterministic
so evaluation regressions are meaningful.

---

## ADR-004 — Deterministic enforcement of promises, not just facts

**Context.** Numeric verification catches invented prices but not "yes, 15% off" or "we
guarantee 150 km" or "we'll call at 2 AM".

**Decision.** `app/agent/reply_guard.py` rewrites or supplements replies for seven classes
of promise and records a `HallucinationFlag`. Discounts above authority also create a real
`Escalation` row.

**Consequence.** Some replies become slightly longer (a caveat is appended) — accepted, in
exchange for never shipping a promise the business cannot honour. Guard text is
deliberately plain so it cannot itself hallucinate numbers.

---

## ADR-005 — One clock, read through `clock.now()`

**Context.** The demo needs time travel: quiet hours, follow-up gaps, the 20:00 report.

**Decision.** All business logic and **all row timestamps** (via `models.utcnow`) read the
simulated clock; the offset persists in `system_state`.

**Consequence.** "Advance 48 hours" produces a coherent database. The cost: naive datetimes
from SQLite must be normalised (`as_utc`) before comparisons — enforced in the few places
that compare.

---

## ADR-006 — Follow-up scheduling is planned by the model, decided by policy

**Context.** A model that decides when to message will eventually message too often, at the
wrong hour, or after an opt-out.

**Decision.** The planner proposes action/channel/time; `policy_engine.clamp()` returns a
`PolicyDecision` with reasons, and only `follow_up`/`wait` become rows. The worker re-checks
consent at send time and defers (not cancels) outside the window.

**Consequence.** Some good nudges are suppressed by conservative caps. That is the correct
direction of error for outbound communication.

---

## ADR-007 — Claim rows with a conditional UPDATE

**Context.** Two scheduler instances (API + worker) are a normal deployment.

**Decision.** `UPDATE followups SET status='sending' WHERE id=? AND status='pending'` and
only proceed when one row changed.

**Consequence.** At-most-once send per row without a distributed lock; a crashed worker can
leave a `sending` row that needs the dead-letter sweep (implemented).

---

## ADR-008 — Scoring excludes the funnel outcome feature

**Context.** Including `has_test_ride_booking` lifted AUC from 0.646 to 0.874.

**Decision.** Exclude it. The score exists to prioritise leads *before* the booking that it
would be predicting.

**Consequence.** An unglamorous AUC is reported (0.646), with the leakage experiment
documented in `docs/results/scoring_metrics.json` rather than quietly dropped.

---

## ADR-009 — The report narrative is generated from aggregates only, and verified

**Context.** LLM-written business reports happily invent percentages.

**Decision.** The narrative receives a JSON of SQL aggregates (plus sampled summaries for
colour). Every number it writes must exist in those aggregates; a failed attempt is retried
once, then the model's prose is discarded entirely in favour of the deterministic summary.
summary with an explicit note.

**Consequence.** Reports are occasionally blunter than a free-form model would be. They are
always true to the database.

---

## ADR-010 — Hot-editable catalog and policy via DB overrides

**Context.** The evaluator may change prices, ranges or discount limits live.

**Decision.** `catalog_overrides` stores per-product patches merged over `data/catalog.json`;
`policy_overrides` stores typed path overrides merged over YAML. Both invalidate caches and
write audit rows. Tools and prompts read through those accessors only.

**Consequence.** No restart needed, at the cost of a merge layer that must be tested (it is,
in `tests/unit/test_smoke.py` and the admin endpoint smoke).

---

## ADR-011 — Simulated outbound is the default; live mode requires an allowlist

**Context.** The brief forbids contacting real customers. Convenience must not defeat that.

**Decision.** `OUTBOUND_MODE=simulated` short-circuits after consent checks; live mode
additionally requires each recipient to be allowlisted. Admin routes are token-guarded.

**Consequence.** The demo cannot accidentally message a real person even if data is
mislabelled. Live sending needs two deliberate settings.

---

## ADR-012 — Template fallback for outbound copy offline

**Context.** The mock is a test double, not a writer; it produced generic follow-up text.

**Decision.** When no live provider is configured, follow-up messages are generated from a
fact-aware template (name, product, next step) and still pass the numeric verifier.

**Consequence.** Offline copy is consistent but not varied; the live path uses the model.

---

## ADR-013 — Streamlit for the operations console

**Context.** Ten pages of internal analytics are needed within the time budget.

**Decision.** Streamlit reading the same database and aggregation functions as the report;
explicit page functions rather than magic multipage routing (`dashboard/views/`).

**Consequence.** Fast to build and easy to review; not a design showcase. The chat UI is a
separate hand-written page because it is customer-facing.

---

## ADR-014 — Evaluation reads state, not just replies

**Context.** A conversation can read beautifully while the workflow behind it is broken.

**Decision.** Scenario checks assert on database rows (escalations, bookings, follow-ups,
DND, consent) as well as reply text; guardrail cases encode promises as forbidden patterns
plus required hedging signals.

**Consequence.** The suite catches silent compliance failures, and the artefacts are
honest about the offline provider. Judge-based quality scoring is deferred until a live
key exists.

---

## ADR-015 — Catalogue figures are dated snapshots, not live pricing

**Context.** The demo has to quote prices. Pulling them live from atherenergy.com at
request time would break in three ways: the pages are JavaScript applications, they differ by
city, and a scrape failure mid-conversation would take down a sales chat. Hard-coding numbers
with no provenance is the opposite failure — nobody can tell a checked figure from an invented
one.

**Decision.** Prices, IDC ranges, top speed and 0–40 km/h times are transcribed from the
official product pages, dated in the catalogue (`verified_on`), with the page recorded
(`source_url`) and the checked fields listed (`verified_fields`). Everything else — real-world
range estimates, accessory prices, finance assumptions, demo offer codes — stays flagged as
unverified in `docs/TODO_VERIFY.md`. The admin override table is the live path: a human who
knows today's price can change it without a deploy, and `tests/unit/test_hot_edit.py` proves
the agent quotes the override on the next turn.

**Consequence.** Every quoted number can be traced to a page and a date, or is explicitly
marked as an estimate. The cost is that the snapshot goes stale; that is why the date is in
the file, in the docs (`docs/TODO_VERIFY.md`) and in the agent's own knowledge base, so a
reviewer sees the age of the data rather than assuming it is live.

---

## ADR-016 — Three files are longer than the brief's 300-line guideline, on purpose

**Context.** The brief asks for files under ~300 lines "where possible". Three exceed it:
`app/agent/orchestrator.py` (541), `app/agent/tool_actions.py` (582) and
`app/agent/mock_llm.py` (589). An evaluator will open all three, so the choice has to be
defensible rather than accidental.

**Decision.** Keep them whole; split the other twenty-odd modules as they grew.

**Why.** Each of the three is a single readable narrative that a reviewer is meant to read
top to bottom:

- `orchestrator.py` is *the loop* the brief asks to be able to walk through — gate, context,
  tool steps, verification, persistence. Splitting it turns one story into four files and a
  mental stack.
- `tool_actions.py` is the write-side surface: every tool that changes a row, in one place,
  so "can the model do X?" is answered by searching one file.
- `mock_llm.py` is a test double: its regexes, scripted replies and their precedence order
  only make sense together, and the ordering bugs it has produced (see the persona and
  golden-QA findings) are exactly the class a split hides.

**Alternatives considered.** Split by tool group (bookings vs lead facts) and by "constants
vs logic". Rejected: the constants *are* the logic here, and the split would create circular
imports between reply builders and the router that selects them.

**Consequence.** A7 in `docs/assignment_compliance.md` is recorded as *Partial*, not hidden.
If the files grow further, the honest next cut is `mock_llm` into `mock_scripts` (data) and
`MockPolicy` (routing), which is the only one of the three with a clean seam.
