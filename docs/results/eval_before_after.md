# Evaluation: before and after

**Change under test.** query expansion in `app/rag/retriever.py`: domain synonyms are appended to the query before hybrid scoring (deterministic, inspectable, no learned rewriter).

| Metric | Before | After | Δ |
|---|---:|---:|---:|
| Top-1 accuracy | 75.0% | 90.0% | +15.0 pp |
| Top-3 accuracy | 90.0% | 95.0% | +5.0 pp |

## Fixed (3)

- How much does servicing cost per year?
- How does it compare with the Ola S1 Pro?
- Is the TVS iQube better for city riding?

## Regressed (0)

None — the change did not cost a single case.

## Still missing (2)

- How much does the Rizta S cost in Bengaluru?
- Is fast charging available at Ather grid points?

Cases that were already right and stayed right are not listed; the counts above are the whole story.

Reproduce: `python -m eval.compare --before <old.json> --after <new.json>`.
