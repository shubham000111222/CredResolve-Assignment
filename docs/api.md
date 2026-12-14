# HTTP API

_Generated from the running app by `python -m scripts.export_openapi`. 23 paths, 9 schemas._

The chat UI and the dashboard are clients of these routes; there is no hidden API.
Admin routes require `X-Admin-Token`.

## admin

| Method | Path | Purpose |
|---|---|---|
| GET | `/admin/catalog` | Read Catalog |
| PATCH | `/admin/catalog/{product_id}` | Patch Catalog |
| DELETE | `/admin/catalog/{product_id}` | Reset Catalog |
| POST | `/admin/clock/advance` | Advance Clock |
| POST | `/admin/clock/reset` | Reset Clock |
| POST | `/admin/failures` | Toggle Failure |
| POST | `/admin/failures/clear` | Clear Failures |
| POST | `/admin/kb/reindex` | Reindex |
| GET | `/admin/optouts` | Optouts |
| GET | `/admin/policy` | Read Policy |
| POST | `/admin/policy` | Update Policy |
| DELETE | `/admin/policy/{path}` | Delete Policy |
| POST | `/admin/report/generate` | Generate Report |
| GET | `/admin/scenarios` | Get Scenarios |
| POST | `/admin/scenarios/{key}/activate` | Activate Scenario |
| GET | `/admin/state` | State |

## chat

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/chat` | Chat |
| POST | `/api/chat/stream` | Chat Stream |

## leads

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/leads` | List Leads |
| POST | `/api/leads/import` | Import Leads Csv |
| POST | `/api/leads/webhook` | Lead Webhook |
| GET | `/api/leads/{lead_id}` | Get Lead |

## ops

| Method | Path | Purpose |
|---|---|---|
| GET | `/healthz` | Healthz |
| GET | `/readyz` | Readyz |

## outbox

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/outbox` | List Outbox |

## Interactive docs

Run the app and open `/docs` (Swagger UI) or `/redoc`.

## Error shape

Validation failures return FastAPI's `422` with a `detail` list. Domain errors return
`4xx` with `{"detail": "..."}`. Model failures are never surfaced as HTTP errors:
the agent answers with a safe fallback, escalates, and records the trace.
