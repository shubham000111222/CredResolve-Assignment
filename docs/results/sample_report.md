# Daily report — 2026-12-15

_Ather Energy · generated 2026-12-14 22:10 · Moderate sample (197 leads). Percentages are indicative._

> Narrative generated deterministically from the aggregates above — this environment has no model key (offline provider), so no model-written prose is shown.

## Key patterns

- 197 leads ingested; 29 test rides booked (14.72% lead-to-test-ride).
- Median first response 0.02 seconds across 161 replies.
- Top objection: range (14 conversations).

## Problems

- 49 follow-ups sent and 39 replies, a 79.59% reply rate.
- 11 lost leads cite 'no_response'.
- 18 guardrail flags and 1 tool errors need review.

## Recommended actions

- **Build an objection play for 'range' in the KB.** — metric: 14 conversations; expected impact: Fewer repeat objections, faster qualification.
- **Tighten the follow-up cadence for leads that replied but did not book.** — metric: 79.59% follow-up reply rate; expected impact: More test rides from the same lead volume.
- **Review every guardrail flag and add the failing case to the eval set.** — metric: 18 flags; expected impact: Lower hallucination rate next run.

## Funnel

| Stage | Count | % of leads |
|---|---:|---:|
| Ingested | 197 | 100.0% |
| Contacted | 39 | 19.8% |
| Engaged | 38 | 19.3% |
| Qualified | 29 | 14.7% |
| Test ride booked | 29 | 14.7% |
| Booking paid | 12 | 6.1% |

## Objections

| Category | Conversations | Unhandled |
|---|---:|---:|
| range | 14 | 0 |
| price | 9 | 0 |
| charging | 8 | 0 |
| competitor | 8 | 0 |
| service | 1 | 0 |

## Lost sales and reasons

| Reason | Leads |
|---|---:|
| no_response | 11 |

## AI operations

| Metric | Value |
|---|---:|
| llm_calls | 627 |
| latency_p50_ms | 1.0 |
| latency_p95_ms | 1.0 |
| error_rate_pct | 0.0 |
| fallback_rate_pct | 0.0 |
| cost_inr_total | 0.0 |
| cost_per_conversation_inr | 0.0 |
| hallucination_flags | 18 |
| tool_errors | 1 |

## Follow-ups and escalations

- Follow-ups sent: 49
- Replied after follow-up: 39 (79.59%)
- Open escalations: 1
- Opt-outs: 7

## Leads needing human attention

- #193 Meera Iyer — discount_above_authority (high)

## Experiments to try

- Offer two specific slots in the first booking prompt and compare booking rate.
- Test Hinglish-first replies against English-first for the same segment.

---
_Narrative source: template. Synthetic data; prices are an illustrative snapshot, not live pricing._