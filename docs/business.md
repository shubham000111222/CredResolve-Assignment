# Business understanding — Ather Energy (illustrative)

> Everything below is a **worked analysis using public information and clearly-labelled assumptions**. Numbers marked *(assumption)* are inputs for the unit-economics model, not Ather's reported figures.

## 1. The business

Ather Energy sells connected electric scooters in India through company-run and partner experience centres. The product is a **premium, software-differentiated scooter** (Rizta family for families, 450 family for performance), sold alongside charging infrastructure (Ather Grid), accessories, service plans and financing.

Two things make the sales problem interesting:

1. **It is a considered purchase.** ₹1.1L-₹1.9L for a two-wheeler is a real financial decision, usually involving a spouse or parent. Buyers research for days, compare 2-3 brands, and ask 10-20 questions before committing.
2. **The category is new.** First-time EV buyers carry legitimate anxieties (range, battery life, apartment charging, resale, subsidy) that a human sales advisor absorbs in conversation. This is exactly where a well-grounded AI agent can help — and exactly where a badly-grounded one does damage.

## 2. Target segments

| Segment | What they need | Entry product | Typical objection |
|---|---|---|---|
| Daily commuters (20-40 km/day) | Low running cost, reliability, quick acceleration | 450S | Price vs a petrol scooter |
| Families (school runs, two-up) | Comfort, seat length, storage, safety | Rizta S / Z | Range with a pillion |
| Young professionals (metro) | Connectivity, design, performance, EMI | 450X | "Is it worth the premium?" |
| First-time EV buyers | Reassurance on charging, battery, resale | Rizta S | Charging at home, battery life |
| Fleet / gig riders (delivery) | Uptime, cost per km, service turnaround | 450S / Rizta | Load, daily km, service downtime |

Segment matters because the **same product fact is persuasive to one segment and irrelevant to another**. A 34-litre boot closes a family buyer and means nothing to a solo commuter.

## 3. The existing human sales journey

```mermaid
flowchart LR
    A[Lead captured<br/>website / walk-in / event / referral] --> B[First call<br/>agent or BDC]
    B --> C[Qualification<br/>km/day, charging, budget, timeline]
    C --> D{Interested?}
    D -- no --> X[Lost<br/>reason often unrecorded]
    D -- yes --> E[Test ride booked]
    E --> F[Test ride at experience centre]
    F --> G[Quote + finance options]
    G --> H{Booked?}
    H -- no --> Y[Follow-up loop<br/>1-3 attempts, then drift]
    H -- yes --> I[Booking amount paid]
    I --> J[Registration, invoice, delivery]
    J --> K[Service + referral loop]
    Y -.-> X
```

Where the process leaks today (observed pattern in two-wheeler retail, *assumption* for this analysis):

- **Speed to lead**: the first response often takes hours. A buyer who has just configured a scooter online is comparing three tabs; the brand that responds first wins a disproportionate share.
- **Qualification depth**: agents ask price first, not `km/day` or `charging access`, so they recommend the wrong variant and lose the customer to a cheaper option that was never right.
- **Follow-up discipline**: follow-ups depend on individual memory. Leads fall out of the funnel silently, and no one records *why*.
- **Consistency**: objection handling quality varies per advisor; subsidy and resale questions get answered with guesses.

## 4. Customer pain points and objections

The seven objections that dominate the funnel, in the order they appear:

| # | Objection | What the customer is really asking |
|---|---|---|
| 1 | Range anxiety | "Will I be stranded?" |
| 2 | Charging at home / apartment | "Can I even charge it where I live?" |
| 3 | Price vs competitors | "Am I overpaying?" |
| 4 | Battery life & replacement cost | "What is the hidden future cost?" |
| 5 | Service network | "Who fixes it, and how fast?" |
| 6 | Subsidy confusion | "Is the price I see real?" |
| 7 | Resale value | "What if I sell it in 3 years?" |

Each has a deterministic fact in `data/kb/` and a guideline for handling it in `data/kb/objection-handling-guidelines.md`.

## 5. Definition of conversion

- **Primary conversion: test ride booked and confirmed.** A booked slot with date, location and model, with the customer confirming.
- **Secondary conversion: booking amount paid** (₹2,500, simulated payment link in this build).
- **Why test ride and not "sale"**: a booking is a real commercial event we can attribute to the agent, happens inside a chat-sized window, and is the strongest leading indicator of sale. The agent is not allowed to take a payment without a booking.

Supporting outcome states: qualified, interested-follow-up, callback requested, needs human, not interested (price / competitor / range / charging / timing), not qualified, opted out, invalid lead.

## 6. Baseline assumptions (clearly labelled)

These are **assumptions**, not Ather data. They are the inputs to `docs/unit_economics.md` and they are all editable in one place (`config/` + the economics script).

| Assumption | Value | Why this number |
|---|---|---|
| Monthly inbound leads (single city) | 1,200 *(assumption)* | Mid-size metro BDC volume |
| Lead → test ride booked (human baseline) | 8% *(assumption)* | Typical considered-purchase two-wheeler retail range |
| Lead → booking paid (human baseline) | 2.5% *(assumption)* | Derived: ~30% of test rides convert to booking |
| Human handled leads per agent per day | 40 *(assumption)* | ~15 min per lead including follow-ups |
| Fully-loaded human cost per handled lead | ₹150 *(assumption)* | ₹450/day capacity cost at ₹6,000/month loaded |
| Median first-response time (human) | 3.5 hours *(assumption)* | Manual call-backs around shifts |
| AI cost per conversation | measured, see `docs/unit_economics.md` | From real `llm_calls` rows |

**What we do not claim:** that AI replaces the human sales team. The design target is that AI handles qualification, product Q&A, objection pre-handling and test-ride booking, then hands a warm, informed customer to a human for the showroom visit — where the human closes.

## 7. Where AI creates measurable value

| Lever | Mechanism in this build | KPI it moves |
|---|---|---|
| Speed to lead | Web chat + webhook ingestion replies in seconds, 24×7 | Median first-response time; lead→engaged rate |
| Qualification depth | Structured fact extraction (`km/day`, charging access, budget, timeline) with conflict detection | Qualified-lead rate; test-ride show-up rate |
| Follow-up discipline | Planner + deterministic policy engine, max 4 attempts, quiet hours respected | Follow-up reply rate; lead→test-ride rate |
| Consistency | Grounded answers from catalog + KB, numeric verifier blocks invented facts | Product accuracy; hallucination rate |
| Structured loss reasons | Disposition + objection taxonomy on every conversation | Lost-sales analytics; pitch/offer iteration speed |
| Cost per conversation | Measured token cost per turn, small model by default | Cost per qualified lead; cost per booking |

## 8. Risks this analysis deliberately accepts

- **Trust**: an AI that invents a price or a subsidy destroys more value than it creates. The guardrail layer (numeric verifier, discount authority, competitor hedging) is not optional.
- **Consent**: outreach in India requires consent and honouring DND/opt-out. Opt-out handling is deterministic and tested, and all outbound traffic goes through a simulated outbox plus an allowlist.
- **Resale/subsidy uncertainty**: the agent is required to say "I don't know" rather than guess. This is a feature, not a gap.

## 9. What "good" looks like at the end of the pilot

If this system ran for 30 days on the assumptions above: ~1,200 leads, ~65% engaged, ~15% test rides booked (up from 8%), ~0 marginal cost per additional conversation, and a nightly report that tells the sales head which objection is costing the most bookings. The evaluation framework in `docs/evaluation.md` is how we would know whether any of that actually happened.
