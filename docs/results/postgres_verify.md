# PostgreSQL verification

Run against a real PostgreSQL server (the `pgserver` wheel bundles the binaries), not SQLite and not a compiled script.

| Stage | Result | Detail |
|---|---|---|
| DDL · 23 tables created | pass | `table count → (23,)` |
| DDL · indexes created | pass | `index count → (67,)` |
| DDL · money is numeric, not float | pass | `bookings.amount_inr → ok` |
| DDL · stage stored as varchar | pass | `leads.stage → ('character varying',)` |
| DDL · a lead round-trips with booleans and timestamps | pass | `insert lead → (1,)` |
| DDL · json column accepts the override payload | pass | `insert catalog override → ok` |
| DDL · json read back with ->> | pass | `patch_json → ('148998',)` |
| DDL · unique constraint rejects a duplicate override | pass | `must be rejected → UniqueViolation: duplicate key value violates unique constraint "uq_catalog_override_product"
DETAIL:  Key (product_id)=(ather-450x) already exists.` |
| `alembic upgrade head` | pass | `INFO  [alembic.runtime.migration] Will assume transactional DDL. / INFO  [alembic.runtime.migration] Running upgrade  -> 65a97d568496, initial schema` |
| HTTP smoke suite (13 steps) | pass | `13/13` · `exit 0` |
| rows written by the suite are in Postgres | pass | `2 leads matched 'E2E %'` |

**8/8 DDL checks passed · migrations ok · e2e 13/13 on Postgres.**

Embeddings are stored as JSON rather than `vector` (ADR-002), so this needs no extension. The pgvector variant for a larger corpus is still **not run** here.

Reproduce with `pip install pgserver 'psycopg[binary]' && python -m scripts.pg_verify`.
