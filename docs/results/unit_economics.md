# Unit economics

_Measured token usage from a six-turn conversation; priced at config/models.yaml list rates._

Conversation: 6 turns · 21 model calls · 24624 input tokens · 446 output tokens (estimated characters/4).

| Model | ₹ / conversation | ₹ / test ride | ₹ / paid booking |
|---|---:|---:|---:|
| gpt-4o-mini | 0.3327 | 2.26 | 5.46 |
| gpt-4o | 5.5457 | 37.67 | 91.06 |
| gemini-2.0-flash | 0.2218 | 1.51 | 3.64 |

WhatsApp template messages add ₹0.336 per conversation at the stated assumption (40% of conversations, 2 messages each).

## Infrastructure

| Conversations / month | ₹ infra / conversation |
|---|---:|
| 1,000 | 1.18 |
| 3,000 | 0.39 |
| 10,000 | 0.12 |

## Totals

- AI cost per conversation: **₹0.67**
- All-in at 1,000 conversations/month: **₹1.85**
- AI cost as % of the ₹2,500 booking amount: **0.03%**
- AI cost as % of an assumed ₹15,000 scooter margin: **0.04%**

## Caveats

- Token counts are measured; prices are list prices from config/models.yaml, not an invoice.
- Offline mock runs cost ₹0, so the live figures are modelled from measured token counts.
- Conversion rates come from synthetic leads and should be replaced with production data.
- Email/SMS transport fees, GST and human-agent time are excluded.

Reproduce with `python -m scripts.unit_economics`.
