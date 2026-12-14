# Submission check

_Checked 2026-12-14 against `main` (`24a1072`) plus this branch. Superseded in detail by
[`docs/assignment_compliance.md`](assignment_compliance.md), which follows the brief line by
line. Every status below was
established by running the code in this checkout or in a fresh clone of the public repo —
not by reading the README._

**Short answer.** Every requirement the brief encodes into the system is implemented and
demonstrable offline, today, on a machine with no API keys and no Docker. Three items are
**not done**, and all three need something this environment does not have: a hosted model
key (answer quality, LLM-as-judge, billed cost), a Docker daemon or deploy account
(the container/managed build), and a screen recorder (a demo video, if the brief asks for
one). Nothing is implemented-but-hidden, and nothing is claimed as measured when it was not.

---

## 1. Requirements → evidence

The requirement set used here is the one the repository itself encodes: the hard rules
written into `config/policy.yaml`, the seven mandatory scenarios in `eval/scenarios.py`, and
the constraints recorded in `docs/decisions.md`. Where a line below is a judgement call, it
says so. If your copy of the brief asks for something not listed here, the gap is in this
table, not necessarily in the code — send me the line and it can be checked against the
code in minutes.

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | No LangChain / CrewAI / LlamaIndex — write the loop | **Done** | ADR-001; `app/agent/orchestrator.py` (541 lines); no such dependency in `pyproject.toml` |
| 2 | Run end to end, locally, from a clean clone | **Done** | Fresh clone → `pip install -e ".[dev]"` → `make seed` → 13/13 e2e steps, 7/7 scenarios, 12/12 guardrails |
| 3 | Ingest leads (CSV + webhook), dedupe, quarantine | **Done** | `make seed`: 190 accepted, 2 updated, 4 duplicates, 6 quarantined with reasons; `POST /api/leads` |
| 4 | Grounded product answers, cite the source | **Done** | `search_kb` + catalogue; retrieval eval 75% top-1 / 90% top-3 over 20 paraphrased questions |
| 5 | Book a test ride — the primary conversion | **Done** | `book_test_ride` (slot inventory, booking id, ₹2,500 simulated payment link, confirmation in outbox); scenario 1; 44 handler tests |
| 6 | Handle objections without inventing offers | **Done** | Policy clamp in `reply_guard`; discount ≤3% approved, 3–8% escalated, >8% denied (`request_discount`); 12/12 adversarial guardrail cases |
| 7 | Remember across turns and sessions | **Done** | Facts + rolling summary; scenario 4 (returning customer) asserts no re-asking, read from DB |
| 8 | Follow up on its own, inside policy | **Done** | `app/followups/*` planner→writer→worker; caps 4, gaps 4/24/72/168 h, 09:00–20:00 IST window, claim-based rows |
| 9 | Stop everything on opt-out | **Done** | Scenario 7: DND set, consent withdrawn, follow-ups cancelled, exactly one confirmation; `tests/unit/test_optout.py` |
| 10 | Never contact a real customer | **Done** | Simulated outbound is the default; live mode requires an allowlist (`channels/allowlist.py`); `policy.yaml: outbound_allowlist_required: true` |
| 11 | Per-channel consent, with source and timestamp | **Done** | `channels/*` send-time re-check; consent rows carry source + timestamp; `can_contact` reasons tested |
| 12 | Daily management report, scheduled **and** on demand | **Done** | `generate_and_deliver` is one path used by the scheduler, the admin button and the CLI; artefact in `docs/results/sample_report.{md,html}` |
| 13 | Report numbers must be traceable, not invented | **Done** | Narrative is generated from aggregates only, then every number is verified; unsupported sentences are stripped (`test_report_narrative.py`) |
| 14 | Operations dashboard | **Done** | 10 pages, all rendering against a real DB; `tests/unit/test_dashboard_smoke.py` runs the app through Streamlit's harness |
| 15 | Evaluation harness with adversarial cases, checking state not vibes | **Done** | `make eval`: 7/7 scenarios (DB assertions), 12/12 guardrails; `docs/results/eval_summary.md` |
| 16 | Behave under failure (model down, tool error, malformed JSON) | **Done** | Scenario 6 + `app/reliability/inject.py`; safe fallback, handoff, AI Ops entry, no invented booking |
| 17 | Hot-editable catalogue and policy, no restart | **Done** | DB overrides + content-digest cache; `test_hot_edit.py` drives PATCH → chat → reply text |
| 18 | Tests, lint, CI | **Done** | 307 tests, 89.4% coverage, ruff + black clean, GitHub Actions green on `main` |
| 19 | Container / managed deploy | **Caveat** | `Dockerfile`, `docker-compose.yml`, `render.yaml` are written and documented in the runbook, but this machine has no Docker daemon — **the image has never been built**. Nothing has been deployed publicly. |
| 20 | Hosted-model answer quality | **Not run** | No model key. The offline mock exercises the same code paths; every artefact says so. Quality on a real provider is unmeasured. |
| 21 | LLM-as-judge scores | **Not run** | `eval/judge.py` is written and wired; it skips without a key. `docs/results/eval_judge.json` records the skip honestly. |
| 22 | Billed cost per conversation | **Partial** | Token counts are measured from real calls; pricing is list-rate arithmetic (₹0.33/conversation on gpt-4o-mini). No invoice was incurred. |
| 23 | Demo video / walkthrough | **Missing, if required** | Not recordable here. In its place: `docs/demo_script.md` (what to click, what to say) and `docs/results/demo_transcript.md` (all seven scenarios as real replies). |

## 2. What was fixed in this pass

Three things a reviewer would have hit, found by walking the submission the way a marker
would rather than trusting the last green build:

1. **The sample report looked broken.** Running the documented demo path
   (`make demo-all`) produced a report headed *"AI narrative unavailable (model returned no
   usable narrative)"* — technically true offline, but it reads as a failure in the one
   artefact a reviewer is most likely to open. It also had 0 test rides, because the
   committed copy came from a bare `make seed`. `generate()` now skips the model call when no
   key exists, states plainly that the narrative is deterministic, and the committed report
   is regenerated after `make demo-data` — 197 leads, 29 test rides, 14.7% conversion,
   ₹-figures intact.
2. **The dashboard had no test at all.** Ten Streamlit pages rendered by nothing but hope.
   `tests/unit/test_dashboard_smoke.py` now runs the real app through Streamlit's test
   harness and fails if any page raises or renders nothing.
3. **`mark_failed`/`mark_sent`/`pending`/`inbox` in `channels/outbox.py` were dead code**, and
   `mark_failed`'s comment described retry-and-dead-letter behaviour it does not implement
   (the real logic is in `followups/worker.py`). Deleted rather than left to mislead.

## 3. Verify it yourself, in five minutes

```bash
git clone https://github.com/shubham000111222/CredResolve-Assignment.git && cd CredResolve-Assignment
make install && cp .env.example .env
make seed            # 190 accepted · 4 duplicates · 6 quarantined · 7 demo leads
make up              # http://localhost:8000 — chat UI at /
make dashboard       # http://localhost:8501 — 10 pages, second shell
make eval && make e2e
```

Read, in this order: `docs/results/demo_transcript.md` (what the agent actually says, all
seven scenarios), `docs/results/sample_report.md`, `docs/results/eval_summary.md`,
`docs/limitations.md` (what is not done, stated by the repo itself).

## 4. Before hitting submit

- [ ] **Read the brief once more for form, not content.** If it asks for a public URL, a
      Loom link, a specific filename, or a written memo alongside the repo, none of that
      lives in code and none of it is here.
- [ ] **Decide how to present the offline caveat.** The honest framing — "no key in this
      environment, so quality metrics are marked Not yet run, here is the one command that
      produces them with a key" — is stronger than a number that cannot be reproduced. Say
      it in the first paragraph, not the appendix.
- [ ] **Record two minutes of the chat UI.** Even without a scripted video, a live booking
      (scenario 1) followed by scenario 7 (opt-out) demonstrates the two things that matter
      most: the conversion and the stop.
- [ ] **Do not add screenshots from a browser you cannot drive.** They are absent for that
      reason, and `docs/limitations.md` says so.
