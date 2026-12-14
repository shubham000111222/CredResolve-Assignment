# Daily report — 2026-12-15

_Ather Energy · generated 2026-12-14 20:00 · Low sample: 197 leads, 0 test rides, 0 model calls. Treat percentages as directional, not significant._

> AI narrative unavailable (model returned no usable narrative) — numbers and deterministic summary only.

## Key patterns

- 197 leads ingested; 0 test rides booked (0.0% lead-to-test-ride).
- Median first response 0.0 seconds across 3 replies.
- Top objection: price (1 conversations).

## Problems

- 0 follow-ups sent and 0 replies, a 0.0% reply rate.
- Loss reasons are not being recorded — the biggest analytical gap right now.
- 0 guardrail flags and 0 tool errors need review.

## Recommended actions

- **Build an objection play for 'price' in the KB.** — metric: 1 conversations; expected impact: Fewer repeat objections, faster qualification.
- **Tighten the follow-up cadence for leads that replied but did not book.** — metric: 0.0% follow-up reply rate; expected impact: More test rides from the same lead volume.
- **Review every guardrail flag and add the failing case to the eval set.** — metric: 0 flags; expected impact: Lower hallucination rate next run.

## Funnel

| Stage | Count | % of leads |
|---|---:|---:|
| Ingested | 197 | 100.0% |
| Contacted | 0 | 0.0% |
| Engaged | 0 | 0.0% |
| Qualified | 0 | 0.0% |
| Test ride booked | 0 | 0.0% |
| Booking paid | 0 | 0.0% |

## Objections

| Category | Conversations | Unhandled |
|---|---:|---:|
| price | 1 | 0 |

## Lost sales and reasons

| Reason | Leads |
|---|---:|

## AI operations

| Metric | Value |
|---|---:|
| llm_calls | 0 |
| latency_p50_ms | 0.0 |
| latency_p95_ms | 0.0 |
| error_rate_pct | 0.0 |
| fallback_rate_pct | 0.0 |
| cost_inr_total | 0 |
| cost_per_conversation_inr | 0.0 |
| hallucination_flags | 0 |
| tool_errors | 0 |

## Follow-ups and escalations

- Follow-ups sent: 0
- Replied after follow-up: 0 (0.0%)
- Open escalations: 0
- Opt-outs: 6

## Experiments to try

- Offer two specific slots in the first booking prompt and compare booking rate.
- Test Hinglish-first replies against English-first for the same segment.

---
_Narrative source: template. Synthetic data; prices are an illustrative snapshot, not live pricing._