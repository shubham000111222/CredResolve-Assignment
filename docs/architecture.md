# Architecture

## 1. Shape of the system

```mermaid
flowchart TB
    subgraph Clients
        W[Chat UI / web widget]
        D[Streamlit dashboard]
        A[Admin scripts / curl]
    end

    subgraph API["FastAPI service"]
        R1["/api/chat, /api/chat/stream"]
        R2["/api/leads, /api/outbox, /api/ingest"]
        R3["/admin/* (token)"]
        ORC[Orchestrator]
        ROUTER[Model router]
        TOOLS[19 validated tools]
        GR[Guardrails<br/>numeric + promise]
        AN[Post-turn analysis]
        SC[Scoring]
        FU[Follow-up engine]
        RE[Reporting engine]
    end

    subgraph Data
        DB[(SQLite / Postgres<br/>23 tables)]
        KB[(KB chunks + embeddings)]
        CFG[config/*.yaml + DB overrides]
    end

    subgraph Outbound
        OB[Outbox]
        SIM[Simulated channel]
        EM[Email]
        WA[WhatsApp]
    end

    W --> R1 --> ORC
    R2 --> ORC
    D --> DB
    R3 --> CFG
    ORC --> ROUTER --> LLM[(OpenAI / Gemini / mock)]
    ORC --> TOOLS --> CFG
    TOOLS --> KB
    ORC --> GR
    ORC --> AN --> SC
    AN --> FU
    FU --> OB
    RE --> OB
    ORC --> OB --> SIM
    OB -. live mode .-> EM
    OB -. live mode .-> WA
    ORC --> DB
    TOOLS --> DB
    FU --> DB
    RE --> DB
```

## 2. Request lifecycle (one turn)

1. **Gate, before the model.** Opt-out/human-handoff phrases are detected by regex. If
   matched, consent is withdrawn, follow-ups are cancelled, and a single confirmation is
   sent transactionally (the DND flag would otherwise block the confirmation itself).
2. **Context.** Lead profile, active facts (with conflicts), rolling summary, last N
   messages, open follow-ups, catalog summary, policy snapshot.
3. **Model call.** Provider chosen by the router from `config/models.yaml`; tools are
   offered as JSON schemas.
4. **Tool calls.** Each call is schema-validated, executed through `tool_impl` →
   `tool_actions`, audited to `tool_calls`, and appended to the transcript as compact
   JSON. A failed tool returns a structured error the model can recover from.
5. **Final text.** Either the model answers directly or after tool results.
6. **Numeric verification.** Every number must appear in tool results or known facts
   (with tolerance for rounding and units). One regeneration is allowed; a second failure
   replaces the reply with a safe fallback and escalates.
7. **Promise guards.** Discount authority, cadence, medical, third-party booking, range
   guarantees, competitor claims, quiet hours, budget-vs-price mismatch.
8. **Persist.** Outbound message, outbox row (idempotency key), lead stage/status,
   audit row, trace id returned to the client.
9. **Post-turn analysis.** Intent, sentiment, objections, facts, disposition, loss reason,
   score refresh, then follow-up planning if appropriate. Failures here are logged and
   never break the reply.

## 3. Why these components

**FastAPI** — typed request/response models, dependency injection for DB and auth, async
SSE for streaming, and a health endpoint trivial to wire to Render's checks.

**SQLAlchemy 2 + Alembic** — the schema is the product here (leads, facts, objections,
bookings, follow-ups, LLM calls, audits). A real migration history matters because the
evaluator may change catalog/policy at runtime; migrations show how schema evolves.

**SQLite by default, Postgres in deployment** — zero-setup local demo, with portable
types (JSON columns, timezone-aware timestamps). `render.yaml` and Compose provide
Postgres. The trade-off is documented in ADR-002.

**Hybrid retrieval (BM25-ish keyword + hashed embeddings)** — deterministic, dependency-free
offline; citations carry chunk ids so answers are auditable. A real embedding model is a
one-line provider swap (`app/rag/embeddings.py`), priced in the economics artefact.

**APScheduler in-process, one code path with the admin button** — a separate worker is one
env flag away, and the report generator is idempotent per day, so double-scheduling cannot
double-send a report.

**Streamlit for the console** — the evaluation is about the agent and the data, not about
hand-writing a React admin app; Streamlit gives ten functional pages in a day, reading the
same database and the same aggregation functions as the report.

## 4. Failure modes and behaviour

| Failure | Symptom | Behaviour | Evidence |
|---|---|---|---|
| Primary LLM down | provider error/timeout | fallback provider answers, `fallback_used` recorded | `llm_calls.fallback_used`, AI Ops page |
| All LLMs down | no text from any provider | safe fallback text, escalation, hallucination flag | scenario `failure` |
| Model invents a number | verifier violation | regenerate once, else safe fallback + flag | guardrails tests, AI Ops |
| Tool crashes | empty/errored tool result | structured error to the model, turn continues | `tool_calls.success=false` |
| Embedding provider down | vector scores unavailable | keyword-only retrieval, metadata says so | `retrieval.evidence.mode` |
| DB slow | latency | timeout budget in the loop, "reply now" injection | `tool_calls.latency_ms` |
| Channel down | transport error | retry with backoff, dead-letter, outbox row stays auditable | `outbox.status` |
| Two schedulers | duplicate sends | conditional-UPDATE claim per row | follow-up tests |
| Report model down | narrative unavailable | deterministic narrative + explicit note | `Report.status`, sample note |

## 5. Data model (selected relationships)

```
Lead 1─n Conversation 1─n Message
Lead 1─n LeadFact        Lead 1─1 LeadSummary
Lead 1─n Objection       Lead 1─n Escalation
Lead 1─n Booking 1─n Payment
Lead 1─n FollowUp        Lead 1─n Outbox
Lead 1─n LLMCall         Lead 1─n ToolCall      Lead 1─n HallucinationFlag
Report (daily)           PolicyOverride         CatalogOverride
AuditLog                 DiscountRequest        SystemState
```

`Message.intent/sentiment` are written by the analysis layer, so analytics does not need
to re-parse transcripts. `Lead.score_explanation` stores the feature attribution used at
decision time — a score change is auditable, not mysterious.

## 6. Concurrency and consistency

- One session per request; the SSE path opens its own session inside the worker thread.
- Follow-up sends claim rows with `UPDATE ... WHERE status='pending'`, so the send is
  idempotent even if two processes poll together.
- Outbound rows carry an `idempotency_key`; the outbox enforces uniqueness.
- Analysis and planning run after the reply is committed; a failure there is logged, not
  surfaced to the customer.

## 7. Extension points

- New channel: implement `SendResult` in `app/channels/` and register the adapter.
- New tool: add a pydantic args model, a schema in `tools.py`, an implementation, and a
  test; policy checks go in the implementation, never in the prompt.
- New report section: add a SQL aggregate and a template block; the verifier picks up new
  numbers automatically.
- Different model: edit `config/models.yaml`; routing, pricing and fallbacks follow.
