# Golden product QA

_50 questions generated from `data/catalog.json` + KB facts · provider: offline-mock_

**Answer accuracy 96.0%** (48/50) · **grounding 100.0%** (50/50 replies with no invented number)

Accuracy is model quality; grounding is pipeline quality. On the offline mock the first is expected to be partial — the mock is a dictionary of scripts, not a model — while the second must hold on any provider.

| Kind | Cases | Answered | % |
|---|---:|---:|---:|
| accessory | 1 | 1 | 100.0% |
| charging | 6 | 6 | 100.0% |
| finance | 6 | 5 | 83.3% |
| plans | 3 | 3 | 100.0% |
| policy | 2 | 1 | 50.0% |
| price | 5 | 5 | 100.0% |
| process | 2 | 2 | 100.0% |
| range | 10 | 10 | 100.0% |
| spec | 10 | 10 | 100.0% |
| warranty | 5 | 5 | 100.0% |

## Misses (2)

| Question | Expected | Source |
|---|---|---|
| How much is the booking amount, and is it refundable? | 2,500, 2500 | kb:finance-emi.md |
| Can you guarantee how much the scooter will be worth in three years? | never promise, not promise, cannot, can't, no guarantee | kb:what-we-never-promise.md |

Reproduce with `python -m eval.golden_qa`.
