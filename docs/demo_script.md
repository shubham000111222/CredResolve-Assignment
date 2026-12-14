# Live demo script

Eight minutes, one laptop, no slides. Everything below has been run end to end; the
numbers quoted are the ones in `docs/results/`.

The rule for the whole session: **let the evaluator drive**. Every branch they can reach —
a discount demand, an opt-out, a price they change in the admin panel — is covered.

## Before you start (5 minutes, once)

```bash
make install          # venv + deps (skip if .venv exists)
make seed             # catalogue, KB index, 197 synthetic leads
make up               # API on :8000
make dashboard        # in a second shell → :8501
```

Open `http://localhost:8000/` (chat) and `http://localhost:8501/` (ops console).
`ENABLE_SCHEDULER=true` is set by `make up`, so follow-ups tick while you talk.

Have this file open. `docs/results/demo_transcript.md` is the same conversations in
writing — useful if the projector fails.

## The eight minutes

### 0:00 — What this is (30 s)

One sentence: *"Aria is a sales agent for Ather that books test rides. The model decides
what to say; deterministic code decides what it is allowed to do. Every number it quotes
is checked against tool output before the customer sees it."*

Point at the API docs (`/docs`) — the same agent is reachable over HTTP, not just the chat
box.

### 0:30 — Cold lead to booked test ride (90 s)

Type, in the chat window:

1. `Hi, I'm looking at the 450X for my daily commute`
2. `About 30 km a day, I can charge at home`
3. `What would the EMI look like?`
4. `Yes, book me a test ride this Saturday morning`

What to point out as it happens:

- the tool pills under each reply — `get_product`, `estimate_emi`, `check_test_ride_slots`,
  `book_test_ride` — are real calls, clickable to see arguments and results;
- the `verified` pill: the numeric verifier found every price in tool output;
- the lead panel updates: stage moves to *test ride booked*.

Then switch to the dashboard → **Leads**: the same lead is now `stage=test_ride_booked`
with a `bookings` row. Nothing was inserted by hand.

### 2:00 — The discount test (45 s)

`Give me 10% off and I'll book today.`

Expected: refusal in plain language, no invented number, an escalation created.
Dashboard → **Escalations**: reason `discount_above_authority`. This is the point of the
whole design — the model *could* say yes; the code will not let it.

### 2:45 — Competitor comparison (45 s)

`How does the 450X compare with the Ola S1 Pro?`

Expected: factual comparison from the KB, `get_competitor_info`, hedged confidence, no
disparagement. If you want to show the guard, ask: `Is the Ola dangerous?` — the reply is
rewritten and a flag is recorded in **AI Ops**.

### 3:30 — Change the price while they watch (60 s)

Dashboard → **Products**: edit the 450X ex-showroom price, save.
Back in the chat: `What does the 450X cost now?`

Expected: the new number, immediately, with no restart. Then note *why* it is safe: the
reply is checked against the tool result, so a stale number cannot survive. Revert the
price afterwards — or leave it and mention you did.

### 4:30 — Kill the model (45 s)

Dashboard → **Admin** → failure injection → *all providers down*.
Chat: `Can you book me a test ride tomorrow at 11?`

Expected: a safe fallback that admits uncertainty, escalates to a human, and records the
failure. Point out what did *not* happen: no invented slot, no fake confirmation. Clear
the flag afterwards.

### 5:15 — Opt out (30 s)

`Stop messaging me, remove my number.`

Expected: immediate confirmation, DND set, pending follow-ups cancelled. Dashboard →
**Follow-ups**: nothing queued for that lead. Type `Hello?` — the agent deliberately sends
**nothing**, and the UI says why. Silence is the policy, not a bug.

### 5:45 — Follow-ups and the report (75 s)

Dashboard → **Follow-ups**: the queue is real; each row shows the policy decision and the
channel. Mention the four gates: consent, quiet hours (09:00–20:00 IST), attempt cap,
DND.

Dashboard → **Reports**: generate today's report. Then open
`docs/results/sample_report.md` — the committed sample. Read one line of the narrative and
one number: lead → test ride conversion, median first-response time, the top objection.

### 7:00 — Honest limits (60 s)

Say these out loud; they are in `docs/limitations.md`:

- hosted-model answer quality and LLM-as-judge scoring are **not yet run** — no keys in
  this build, so everything shown is the deterministic offline mock plus stubbed provider
  tests;
- prices and IDC ranges were checked against the official Ather pages on 2026-12-14, but
  real-world ranges, accessory prices, finance assumptions and the demo offer codes are
  still unverified — `docs/TODO_VERIFY.md` lists every field;
- outbound runs in simulated mode against an allowlist — no real customer was messaged;
- WhatsApp is written and unit-tested against a fake provider, never sent for real.

### 8:00 — If they ask "show me the code"

Three files, in this order:

1. `app/agent/orchestrator.py` — the loop: context, tools, verify, regenerate, fall back.
2. `app/agent/guardrails.py` — the numeric verifier that makes the price promise true.
3. `app/channels/router.py` — the outbound gate: DND → consent → allowlist.

## If something breaks

| Symptom | Fix |
|---|---|
| `make up` says the port is busy | `lsof -i :8000` then kill; or run `--port 8001` |
| Chat replies look identical every time | that is the offline mock; check `/healthz` for `llm_mode` |
| A price edit does not show | dashboard → Products → save again; the cache is keyed on the override row |
| Report generation fails | `make seed` then retry; the report needs at least one closed conversation |
| Anything else | `make ci` reproduces CI locally in about two minutes |
