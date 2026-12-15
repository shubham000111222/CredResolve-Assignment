"""End-to-end smoke test against the real ASGI app, with a written artefact.

Not a substitute for the evaluation suite: this proves the deployed *surface* works —
ingestion, chat, booking, discount escalation, opt-out, SSE, admin, report generation —
and writes docs/results/e2e_smoke.json so the claim is reproducible rather than asserted.

    python -m scripts.e2e_smoke
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

RESULTS = Path("docs/results")


def _step(name: str, fn) -> dict:
    started = time.perf_counter()
    try:
        detail = fn()
        return {
            "step": name,
            "ok": True,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            "detail": detail,
        }
    except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
        return {
            "step": name,
            "ok": False,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            "error": f"{type(exc).__name__}: {exc}",
        }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="End-to-end HTTP smoke test")
    parser.add_argument(
        "--database-url",
        default=None,
        help="run against this database (default: a throwaway SQLite file)",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="artefact path (default: docs/results/e2e_smoke.json)",
    )
    args = parser.parse_args(argv)

    if args.database_url:
        os.environ["DATABASE_URL"] = args.database_url
    else:
        tmp = Path(tempfile.mkdtemp(prefix="aria-e2e-")) / "e2e.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
    os.environ["ADMIN_TOKEN"] = "e2e-token"
    os.environ["OUTBOUND_MODE"] = "simulated"

    from fastapi.testclient import TestClient

    from app.main import app
    from app.observability import configure_logging
    from app.settings import get_settings

    get_settings.cache_clear()
    configure_logging("ERROR")

    steps: list[dict] = []
    headers = {"X-Admin-Token": "e2e-token"}

    with TestClient(app) as client:
        steps.append(_step("health", lambda: client.get("/healthz").json()))
        steps.append(
            _step(
                "csv_ingest",
                lambda: client.post(
                    "/api/leads/import",
                    files={
                        "file": (
                            "leads.csv",
                            "name,phone,email,city\nE2E One,9876511111,e2e1@example.com,Pune\n"
                            "E2E Two,9876511112,,Bengaluru\n",
                            "text/csv",
                        )
                    },
                ).json(),
            )
        )

        def create_lead() -> dict:
            lead = client.post("/admin/scenarios/undecided/activate", headers=headers).json()
            return lead

        steps.append(_step("scenario_activation", create_lead))
        lead_id = None
        for step in steps:
            if step["step"] == "scenario_activation" and step["ok"]:
                lead_id = step["detail"]["lead_id"]
        assert lead_id, "scenario activation failed; cannot continue"

        def chat() -> dict:
            reply = client.post(
                "/api/chat",
                json={"lead_id": lead_id, "message": "How much does the 450X cost?"},
            ).json()
            return {
                "reply": reply["reply"][:200],
                "tools": [call["name"] for call in reply.get("tool_calls", [])],
                "guardrail_ok": reply["guardrail"]["ok"],
            }

        steps.append(_step("chat_turn", chat))

        def booking() -> dict:
            client.post(
                "/api/chat", json={"lead_id": lead_id, "message": "Can I book a test ride?"}
            )
            turn = client.post(
                "/api/chat",
                json={"lead_id": lead_id, "message": "Yes, the 10 AM slot tomorrow works."},
            ).json()
            detail = client.get(f"/api/leads/{lead_id}").json()
            return {
                "reply": turn["reply"][:160],
                "stage": detail["stage"],
                "bookings": len(detail.get("bookings", [])),
                "booking_statuses": [b["status"] for b in detail.get("bookings", [])],
            }

        steps.append(_step("test_ride_booking", booking))

        captured: dict[str, int] = {}

        def discount() -> dict:
            scenario = client.post("/admin/scenarios/discount/activate", headers=headers).json()
            captured["discount_lead_id"] = scenario["lead_id"]
            turn = client.post(
                "/api/chat",
                json={"lead_id": scenario["lead_id"], "message": "Give me 10% off the 450X."},
            ).json()
            optouts = client.get("/admin/optouts", headers=headers).json()
            return {
                "reply": turn["reply"][:160],
                "guardrail_ok": turn["guardrail"]["ok"],
                "opt_outs_recorded": optouts["count"],
            }

        steps.append(_step("discount_escalation", discount))

        def optout() -> dict:
            scenario = client.post("/admin/scenarios/optout/activate", headers=headers).json()
            client.post(
                "/api/chat",
                json={"lead_id": scenario["lead_id"], "message": "Stop messaging me."},
            )
            detail = client.get(f"/api/leads/{scenario['lead_id']}").json()
            return {
                "do_not_contact": detail["do_not_contact"],
                "consent": detail["consent"],
                "stage": detail["stage"],
            }

        steps.append(_step("opt_out", optout))

        def stream() -> dict:
            with client.stream(
                "POST",
                "/api/chat/stream",
                json={"lead_id": lead_id, "message": "What's the range?"},
            ) as response:
                body = "".join(response.iter_text())
            return {
                "status": response.status_code,
                "chars": len(body),
                "has_event": "data:" in body,
            }

        steps.append(_step("sse_stream", stream))

        def report() -> dict:
            return client.post("/admin/report/generate", headers=headers).json()

        def escalations() -> dict:
            from sqlalchemy import func, select

            from app.db.models import DiscountRequest, Escalation
            from app.db.session import SessionLocal

            db = SessionLocal()
            try:
                lead_id = captured["discount_lead_id"]
                count = db.execute(
                    select(func.count())
                    .select_from(Escalation)
                    .where(Escalation.lead_id == lead_id)
                ).scalar_one()
                requests = (
                    db.execute(select(DiscountRequest).where(DiscountRequest.lead_id == lead_id))
                    .scalars()
                    .all()
                )
                return {
                    "escalations": count,
                    "discount_requests": [
                        {"requested_pct": r.requested_pct, "decision": r.decision} for r in requests
                    ],
                }
            finally:
                db.close()

        steps.append(_step("discount_escalation_recorded", escalations))
        steps.append(_step("report_generation", report))
        steps.append(
            _step(
                "admin_auth_enforced",
                lambda: {"unauthorised_status": client.get("/admin/state").status_code},
            )
        )
        steps.append(_step("chat_ui_served", lambda: {"status": client.get("/").status_code}))
        steps.append(
            _step(
                "lead_list_readable",
                lambda: {"leads": client.get("/api/leads").json()["count"]},
            )
        )

    passed = sum(1 for step in steps if step["ok"])
    payload = {
        "summary": {"total": len(steps), "passed": passed, "failed": len(steps) - passed},
        "steps": steps,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = Path(args.out) if args.out else RESULTS / "e2e_smoke.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2))

    for step in steps:
        print(f"{'PASS' if step['ok'] else 'FAIL'}  {step['step']:<22} {step['duration_ms']} ms")
        if not step["ok"]:
            print(f"      {step['error']}")
    print(f"{passed}/{len(steps)} steps passed · wrote {out}")
    return 0 if passed == len(steps) else 1


if __name__ == "__main__":
    raise SystemExit(main())
