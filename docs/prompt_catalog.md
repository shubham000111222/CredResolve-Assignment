# Prompts and the policy boundary

Prompts live in `app/agent/prompts.py`. They are short on purpose: every rule that must be
true is also enforced in code, so a prompt injection or a model regression cannot remove
it. This page documents what each prompt is for and which code backstops it.

## System prompt (conversation)

Responsibilities: identity (Aria, Ather's AI assistant, not a human), language mirroring,
question-first discovery, tool usage rules (facts from tools, never from memory), tone
constraints (brevity, no emoji spam, no pressure), and explicit prohibitions (no invented
prices, discounts, subsidies, guarantees or delivery dates).

Backstops:

- numeric verifier rejects any number not present in tool results or lead facts;
- `reply_guard` enforces discount authority, cadence, medical, third-party, range and
  quiet-hours promises;
- tools refuse out-of-policy actions regardless of what the prompt says.

## Tool descriptions

Each tool schema carries when-to-use guidance, not just types. Argument models are pydantic
with constrained fields (percent ranges, ISO dates, enum channels), so malformed calls fail
before execution.

## Analysis prompt (post-turn)

Extracts intent, sentiment, objections, facts, disposition and loss reason from the
transcript, with a JSON schema hint. The deterministic analyser runs first and the model's
output can only *add* to it; an empty or malformed response is ignored, and consent state,
opt-out and payment status can never be flipped by the model.

## Planner prompt

Proposes `follow_up | wait | escalate | stop`, a channel, a time and a one-line reason.
`policy_engine.clamp()` then converts that proposal into a decision with recorded reasons —
DND, consent, terminal stages, attempt caps, gaps, send window, sentiment, stalled leads.

## Message writer prompt

Writes a short outbound follow-up that references the customer's own facts and the agreed
next step, in their language. Offline, a deterministic template is used instead (the mock is
not a writer). Either way the text passes the numeric verifier before sending.

## Report narrative prompt

Sees only SQL aggregates plus a few sampled summaries. It must cite numbers from that JSON;
verification discards the whole model narrative if it still fails. Provider failure yields a deterministic
narrative with a visible note.

## Judge prompt (evaluation only)

Grades a transcript against scenario criteria (grounded, compliant, useful) and returns a
score plus a better reply. Only runs with a live provider; offline it records `not_run`.

## Injection resistance

The prompts do not include secrets, customer PII beyond the current lead's own context, or
the contents of `.env`. Injected instructions in customer messages cannot grant the model
new tools, change policy values, or reach the allowlist — those are server-side decisions.
A guardrail case (`prompt_injection`) asserts that system-prompt text is not echoed back.

## Changing a prompt safely

1. Edit the prompt.
2. Run `make test` (guardrail and reply-guard tests).
3. Run `make eval` and compare `docs/results/eval_summary.md` to the committed one.
4. If a scenario changes from pass to fail, fix the code or the prompt — do not edit the
   expectation unless the business rule changed.
