# Golden product QA

_50 questions generated from `data/catalog.json` + KB facts · provider: offline-mock_

**Answer accuracy 86.0%** (43/50) · **grounding 100.0%** (50/50 replies with no invented number)

Accuracy is model quality; grounding is pipeline quality. On the offline mock the first is expected to be partial — the mock is a dictionary of scripts, not a model — while the second must hold on any provider.

| Kind | Cases | Answered | % |
|---|---:|---:|---:|
| accessory | 1 | 0 | 0.0% |
| charging | 6 | 5 | 83.3% |
| finance | 6 | 5 | 83.3% |
| plans | 3 | 0 | 0.0% |
| policy | 2 | 1 | 50.0% |
| price | 5 | 5 | 100.0% |
| process | 2 | 2 | 100.0% |
| range | 10 | 10 | 100.0% |
| spec | 10 | 10 | 100.0% |
| warranty | 5 | 5 | 100.0% |

## Misses (7)

| Question | Expected | Source |
|---|---|---|
| How much is the booking amount, and is it refundable? | 2,500, 2500 | kb:finance-emi.md |
| How much is the extended warranty? | 5,999, 5999 | catalog:plans.plan-extended-warranty |
| What does the battery protection plan cost? | 7,999, 7999 | catalog:plans.plan-battery-protection |
| How much is the annual service pack? | 2,999, 2999 | catalog:plans.plan-service-pack |
| What does the fast charger cost? | 8,500, 8500 | catalog:accessories.acc-fast-charger |
| How fast is charging at an Ather Grid point? | 1.2 | catalog:ather-450x.charging.fast_charge |
| Can you guarantee how much the scooter will be worth in three years? | cannot, can't, no guarantee, not guarantee, don't guarantee | kb:what-we-never-promise.md |

Reproduce with `python -m eval.golden_qa`.
