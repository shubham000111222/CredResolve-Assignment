# Retrieval evaluation

**Top-1 90.0% · Top-3 95.0%** over 20 paraphrased questions.

hash-embedder-v1 (offline). A real embedding model should improve this.

| Question | Expected docs | Top-1 doc | Hit |
|---|---|---|---|
| What is the on-road price of the 450X? | products-overview, finance-emi | finance-emi.md | ✅ |
| How much does the Rizta S cost in Bengaluru? | products-overview, finance-emi | warranty-battery.md | ❌ |
| What range does the 450X actually give in city traffic? | range-real-world | range-real-world.md | ✅ |
| How long does it take to charge at home? | charging-at-home | charging-at-home.md | ✅ |
| Can I charge it in my apartment society? | charging-at-home | charging-at-home.md | ✅ |
| What is the battery warranty? | warranty-battery | warranty-battery.md | ✅ |
| How much does servicing cost per year? | service-network, warranty-battery | service-network.md | ✅ |
| What is the booking amount? | finance-emi, test-ride-process | test-ride-process.md | ✅ |
| What EMI will I pay for 36 months? | finance-emi | finance-emi.md | ✅ |
| Is there any subsidy or FAME benefit left? | subsidy-faqs | subsidy-faqs.md | ✅ |
| How does it compare with the Ola S1 Pro? | objection-handling-guidelines | objection-handling-guidelines.md | ✅ |
| Is the TVS iQube better for city riding? | objection-handling-guidelines, products-overview | products-overview.md | ✅ |
| What is the resale value after three years? | resale-value | resale-value.md | ✅ |
| Can I exchange my old petrol scooter? | exchange | exchange.md | ✅ |
| What happens if I want to cancel my booking? | test-ride-process, finance-emi | test-ride-process.md | ✅ |
| What is the refund policy on the booking amount? | finance-emi, test-ride-process, what-we-never-promise | test-ride-process.md | ✅ |
| Do I need a licence for the test ride? | test-ride-process | test-ride-process.md | ✅ |
| How long does the test ride take? | test-ride-process | test-ride-process.md | ✅ |
| What top speed does the 450 Apex reach? | products-overview | products-overview.md | ✅ |
| Is fast charging available at Ather grid points? | charging-at-home, products-overview | warranty-battery.md | ◐ |

Reproduce with `python -m eval.retrieval_eval`.
