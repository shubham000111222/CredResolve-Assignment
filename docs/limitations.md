# Limitations

Written as a list of what is genuinely missing, because a demo that claims completeness is
the easiest thing to disprove in a live evaluation.

## Environment and provider

1. **No live model in this environment.** `api.openai.com` is unreachable and no key is
   configured, so the default provider is a scripted mock. Workflow, guardrails, follow-ups,
   reporting and economics are demonstrated; *model quality* is not.
   Live quality, judge scores and billed cost are **Not yet run**.
2. **The mock is a test double.** Its replies are functional and deterministic, not
   natural. It deliberately returns empty structured output so the analysis fallbacks are
   exercised.
3. **No public deployment.** `render.yaml` and Compose are ready, but no cloud account was
   configured. The README names the URL as a placeholder.

## Retrieval

4. **75% top-1 / 90% top-3** with the offline hash embedder on 20 paraphrase questions.
   Misses are listed in the artefact (Rizta pricing, battery warranty, servicing cost, iQube
   comparison, grid charging). A real embedding model and synonym expansion are the fix.
5. **12 documents** is a small corpus. Chunking is heading-aware; table-heavy documents are
   the weakest case.

## Data and analytics

6. **All data is synthetic**, including the 195 outcomes used to train scoring. AUC 0.646 is
   honest but not evidence of real-world lift.
7. **Conversion rates are artificially high** in the replayed history (about 15% lead to
   test ride) because the scripted customers are cooperative. The report labels its own
   sample confidence for this reason.
8. **The daily report is a snapshot**, not a time series with trend charts; DoD/WoW deltas
   are computed, but there is no historical warehouse.

## Channels

9. **WhatsApp has not sent a real message.** Both transports are now covered with faked
   providers — email (Resend payload, bearer token, failure handling) and WhatsApp (Twilio
   URL, basic auth, `whatsapp:` addressing, missing-credential error). The allowlist gate
   sits in front of both. Nothing has been delivered through Twilio itself.
10. **No inbound webhook signature verification for WhatsApp** (Twilio's `X-Twilio-Signature`);
    the CRM-style webhook has HMAC validation.

## Operations

11. **SQLite in CI.** Postgres DDL and JSON columns are portable, but CI and the demo use
    SQLite; the Postgres path has not been exercised in this environment.
12. **Single-process scheduler.** APScheduler runs in the API process for the demo; the
    worker is claim-safe, but there is no distributed queue (Celery/Redis) for horizontal
    scaling.
13. **Admin auth is a shared token**, not RBAC; rate limiting is per-instance.
14. **No browser automation** in this environment, so UI screenshots are not committed.

## Product behaviour

15. **Conflict handling is targeted** (budget vs price, explicit contradictions), not a
    general consistency engine.
16. **Hinglish handling** is pattern-based in the mock and prompt-guided for a real model;
    it is not systematically evaluated.
17. **Payments are simulated.** The ₹2,500 link is a demo URL; no gateway integration.
18. **No human-agent console** beyond the escalation queue; a real team would need
    assignment, SLAs and a reply channel back into the conversation.

## Evaluation surface

19. **No persona simulator.** The seven mandatory scenarios are scripted, not played by a
    model posing as a customer. A real persona suite (Hinglish, rude, fleet buyer, prompt
    injector) needs a live model to be more than a second copy of the scenario scripts.
20. **The judge and the cross-model benchmark are unrun.** `eval/rubrics.yaml`, the weighted
    scoring, `eval/human_labels.csv` and `benchmarks/compare_models.py` are all wired; every
    hosted model is recorded as `not_run`. The 20 sampled turns in `human_labels.csv` are
    **unlabelled on purpose** — a human has to score them before judge–human kappa means
    anything.
21. **Plans and accessories have no tool.** Their prices are in `data/catalog.json` but no
    tool exposes them, so "how much is the extended warranty" lands on retrieval instead of
    a structured answer. Five of the seven golden-QA misses trace to this; the fix is one
    `get_plan` tool.
22. **No calibration plot.** Scoring metrics (AUC, Brier, base rate) are committed; the
    reliability curve is not.

## What I would do next, in order

1. Run the same suite and benchmark against a live model; publish judge scores and billed
   cost (the harness already supports both).
2. Swap the hash embedder for a real embedding model and re-run the retrieval eval; add
   synonym expansion for product names.
3. Retrain scoring on production conversions and monitor calibration, not just AUC.
4. Move to Postgres + a dedicated worker, add a distributed rate limiter.
5. Add WhatsApp inbound with signature verification and an operator reply path.
6. Build a retention/erasure job and per-user admin accounts.
