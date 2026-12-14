| model | ROC AUC | Brier | mean predicted | base rate |
|---|---|---|---|---|
| logistic_regression | 0.6463 | 0.1173 | 0.1195 | 0.1429 |
| gradient_boosting | 0.6361 | 0.1187 | 0.0915 | 0.1429 |

Selected: **logistic_regression** (highest AUC).

| feature | importance |
|---|---|
| response_speed | 0.1712 |
| has_consent_any | 0.147 |
| has_whatsapp_consent | 0.147 |
| objections_count | 0.1095 |
| has_budget_fact | 0.0963 |
| language_non_english | 0.088 |
