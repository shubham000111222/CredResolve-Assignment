# Unit economics

Every figure here comes from `llm_calls` rows written during a real six-turn conversation
through the pipeline (`python -m scripts.unit_economics`), priced at the list rates in
`config/models.yaml`. Token counts are measured; **prices are list prices, not an invoice.**

## 1. The formula

```
tokens        = SUM(llm_calls.in_tokens, llm_calls.out_tokens)          # measured
model_cost    = tokens_in × price_in/1M + tokens_out × price_out/1M      # config/models.yaml
cost/turn     = model_cost / turns
cost/convo    = model_cost (+ WhatsApp template fees, if used)
cost/ride     = cost/convo / P(lead → test ride)
cost/booking  = cost/convo / P(lead → paid booking)
all-in/conv   = cost/convo + infra/convo + channel fees
```

## 2. Measured input

| Quantity | Value |
|---|---:|
| Turns in the measured conversation | 6 |
| Model calls (chat + analysis + planner + post-processing) | 21 |
| Input tokens | 24,624 |
| Output tokens | 446 |
| INR per USD used | 84.0 |

The 21 calls for 6 turns is the number that matters: ~3.5 model calls per turn is where the
money goes (chat turn, tool loop, post-turn analysis, occasional planner).

## 3. Cost by model

| Model | ₹ / conversation | ₹ / test ride | ₹ / paid booking |
|---|---:|---:|---:|
| **gpt-4o-mini** (primary) | **0.33** | **2.26** | **5.46** |
| gemini-2.0-flash (fallback) | 0.22 | 1.51 | 3.64 |
| gpt-4o (escalation / judge) | 5.55 | 37.67 | 91.06 |

Conversion rates used: 14.72% lead → test ride, 41.38% test ride → paid booking, both from the
measurement run's own funnel (`docs/results/unit_economics.json`), not assumed. The
`unit_economics.json` total of **₹0.67** per conversation is the same number plus the
₹0.336 WhatsApp template assumption; ₹0.33 is the model cost alone.

## 4. Infra and channel

| Conversations / month | ₹ infra / conversation | Assumption |
|---|---:|---|
| 1,000 | 1.18 | $14/month host + Postgres |
| 3,000 | 0.39 | same host |
| 10,000 | 0.12 | same host |

WhatsApp template messages add **₹0.336** per conversation at the stated assumption (40% of
conversations, 2 messages, $0.005/message). Web chat adds nothing. Booking payment is
simulated, so no gateway fee is counted — a real ₹2,500 payment at 2% would add ₹50, which
dwarfs the model cost and is the honest headline of this section.

## 5. Sensitivity

Derived by arithmetic from the measured tokens above — not separately measured:

| Change | Effect on ₹ / conversation | ₹ / test ride (at 14.72%) |
|---|---:|---:|
| Baseline (gpt-4o-mini, 6 turns) | 0.33 | 2.26 |
| Conversion falls to 8% | 0.33 | **4.16** |
| Conversion rises to 25% | 0.33 | **1.33** |
| Conversation runs 3 turns | 0.17 | 1.13 |
| Conversation runs 10 turns | 0.55 | 3.77 |
| Every turn escalated to gpt-4o | 5.55 | 37.67 |

Two conclusions that hold under every row:

1. **Model cost is not the constraint.** At 1,000 conversations/month, all-in is about
   **₹1.85**, or **0.03%** of a ₹2,500 booking. Conversion rate moves cost-per-ride by 3×;
   model choice moves it by 17×; both are irrelevant next to the ₹2,500 of revenue the
   booking represents.
2. **Turn count is the lever an engineer controls.** Halving conversation length halves model
   cost with no model change. That is why the agent asks at most two questions per message
   and books rather than chats.

## 6. Against the human baseline

`docs/business.md` states the human assumptions explicitly: **₹150 of agent cost per handled
lead**, 8% lead → test ride, first response measured in hours. This is an assumption in the
brief's sense, not a measurement, and it is labelled that way in the report.

| | Human assumption | Aria (measured) |
|---|---:|---:|
| Cost per handled lead | ₹150 (assumed) | ₹0.33 (measured) + ₹1.18 infra |
| Cost per test ride at 8% | ₹1,875 | ₹4.16 (at the same 8% conversion) |
| Response time | hours | 0.02 s median first response (measured) |

The comparison is deliberately conservative: it gives the human the *same* conversion rate.
The claim is about cost per touch and speed, not about selling better.

## 7. What is excluded, and why

- **Billed cost.** No invoice was incurred; outages and retries are free on the mock.
- **GST, card fees, DLT/WhatsApp business fees** beyond the flat template assumption.
- **Human escalation cost** — escalations hand to a person, who costs money; the funnel here
  produces few enough that it does not change the total.
- **Engineering time**, which dominates any real launch.

Reproduce: `make economics` → `docs/results/unit_economics.{json,md}`.
