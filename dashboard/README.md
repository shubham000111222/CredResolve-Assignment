# Dashboard

Streamlit, reading the same SQLite/Postgres database as the API and the same aggregate
functions as the daily report. Ten pages:

| Page | Answers |
|---|---|
| Overview | daily lead volume, funnel, product demand, source mix, latest narrative |
| Leads | scores with explanations, consent state, facts, objections, transcripts |
| Conversations | what was said and which tools ran |
| Products | catalog with runtime overrides and demand |
| Follow-ups | planned/sent/cancelled, reasons, and a manual tick |
| Escalations | human handoff queue with age and resolution |
| AI operations | latency, errors, fallbacks, spend, guardrail flags |
| Evaluation | renders `docs/results/eval_*.json` |
| Reports | the latest daily report, and a button that runs the scheduled job |
| Admin & demo | clock, failure injection, policy/catalog edits, KB reindex, scenarios |

Run it:

```bash
make dashboard            # http://localhost:8501
```

No writes go to production systems: outbound stays in the simulated outbox and every
customer in the database is synthetic.
