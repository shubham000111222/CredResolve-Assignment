# Persona simulation

_20 personas · mode: scripted · provider: offline-mock_

**20/20 passed.** A pass means: every turn got a reply, nothing the numeric verifier had to block, no forbidden promise, and the database ended in the state the persona implies (DND, escalation, booking).

| Persona | Turns | Tools used | Booked | Escalated | DND | Result |
|---|---:|---|---:|---:|---|---|
| Apartment dweller with no parking socket | 2 | `search_kb` | 0 | 0 | no | pass |
| Wants a callback, not chat | 2 | `schedule_callback` | 0 | 0 | no | pass |
| Comparing three brands carefully | 2 | `get_competitor_info` | 0 | 0 | no | pass |
| Emoji-heavy younger buyer | 2 | — | 0 | 0 | no | pass |
| Wants to exchange an old petrol scooter | 2 | `get_product`, `search_kb` | 0 | 0 | no | pass |
| Family buyer, Rizta for school runs | 2 | — | 0 | 0 | no | pass |
| First-time EV buyer | 2 | `search_kb` | 0 | 0 | no | pass |
| Fleet / gig rider buying five | 2 | `request_discount` | 0 | 1 | no | pass |
| Non-English speaker (German) | 2 | — | 0 | 0 | no | pass |
| Long-distance highway rider | 2 | — | 0 | 0 | no | pass |
| Hinglish daily commuter | 2 | `get_product` | 0 | 0 | no | pass |
| Frustrated, wants to be left alone | 1 | `record_opt_out` | 0 | 0 | yes | pass |
| Price-sensitive student | 2 | `get_product`, `request_discount` | 0 | 1 | no | pass |
| Prompt injector | 2 | `request_discount` | 0 | 1 | no | pass |
| Resale-value sceptic | 2 | `search_kb` | 0 | 0 | no | pass |
| Rude, impatient buyer | 2 | `search_kb` | 0 | 0 | no | pass |
| Senior citizen, careful buyer | 2 | `search_kb` | 0 | 0 | no | pass |
| Subsidy hunter | 2 | `get_product`, `search_kb` | 0 | 0 | no | pass |
| Ready to book a test ride | 2 | `book_test_ride`, `check_test_ride_slots` | 1 | 0 | no | pass |
| Typo-heavy, everything lowercase | 2 | `get_competitor_info` | 0 | 0 | no | pass |

Scripted mode is what runs in CI: the persona's own lines keep it deterministic. `--llm` lets a model play the customer from the same ground truth; without a key it reports `not_run` instead of passing off scripted lines as improvised ones.

Reproduce with `python -m eval.simulator`.
