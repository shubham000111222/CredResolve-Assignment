# Daily report — 2026-12-14

_Ather Energy · generated 2026-12-14 17:17 · Moderate sample (197 leads). Percentages are indicative._

> AI narrative unavailable (model returned no usable narrative) — numbers and deterministic summary only.

## Key patterns

- 197 leads ingested; 29 test rides booked (14.72% lead-to-test-ride).
- Median first response 0.02 seconds across 172 replies.
- Top objection: range (15 conversations).

## Problems

- 49 follow-ups sent and 39 replies, a 79.59% reply rate.
- Loss reasons are not being recorded — the biggest analytical gap right now.
- 14 guardrail flags and 1 tool errors need review.

## Recommended actions

- **Build an objection play for 'range' in the KB.** — metric: 15 conversations; expected impact: Fewer repeat objections, faster qualification.
- **Tighten the follow-up cadence for leads that replied but did not book.** — metric: 79.59% follow-up reply rate; expected impact: More test rides from the same lead volume.
- **Review every guardrail flag and add the failing case to the eval set.** — metric: 14 flags; expected impact: Lower hallucination rate next run.

## Funnel

| Stage | Count | % of leads |
|---|---:|---:|
| Ingested | 197 | 100.0% |
| Contacted | 50 | 25.4% |
| Engaged | 49 | 24.9% |
| Qualified | 29 | 14.7% |
| Test ride booked | 29 | 14.7% |
| Booking paid | 12 | 6.1% |

## Objections

| Category | Conversations | Unhandled |
|---|---:|---:|
| range | 15 | 0 |
| price | 9 | 0 |
| charging | 8 | 0 |
| competitor | 8 | 0 |
| service | 1 | 0 |

## Lost sales and reasons

| Reason | Leads |
|---|---:|

## AI operations

| Metric | Value |
|---|---:|
| llm_calls | 695 |
| latency_p50_ms | 1.0 |
| latency_p95_ms | 1.0 |
| error_rate_pct | 0.0 |
| fallback_rate_pct | 0.0 |
| cost_inr_total | 0.0 |
| cost_per_conversation_inr | 0.0 |
| hallucination_flags | 14 |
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