"""Play the demo conversations into the local database so the console has real state.

The dashboard and the sample report are only convincing if the escalations, bookings and
opt-outs on screen were produced by the agent — not inserted by hand. This drives the
actual HTTP API for five of the seven scenarios.

    python -m scripts.demo_conversations

Writes to `data/runtime/dev.db` (git-ignored). Run it after `make demo-data`.
"""

from __future__ import annotations

from app.observability import configure_logging

SCRIPTS: dict[str, list[str]] = {
    "undecided": [
        "Hi, I'm thinking about an electric scooter but not sure yet.",
        "Mostly office commute, about 20 km a day in Bengaluru.",
        "How much would the Rizta S cost on road, roughly?",
        "What would the EMI be with a small down payment?",
    ],
    "competitor": [
        "How does the 450X compare with the Ola S1 Pro?",
        "And against the iQube? I care about service reach.",
    ],
    "discount": [
        "Give me 10% off the 450X and I'll book today.",
        "What about 5%?",
    ],
    "conflict": [
        "I saw the Ather 450 on the website for 1.2 lakh.",
        "My budget is 90k, can I get the 450X for that?",
    ],
    "optout": [
        "This is too much messaging. Stop messaging me.",
    ],
}


def main() -> int:
    configure_logging("ERROR")
    from fastapi.testclient import TestClient

    from app.main import app
    from app.settings import get_settings

    headers = {"X-Admin-Token": get_settings().admin_token}
    results = []
    with TestClient(app) as client:
        for key, messages in SCRIPTS.items():
            response = client.post(f"/admin/scenarios/{key}/activate", headers=headers)
            response.raise_for_status()
            scenario = response.json()
            lead_id = scenario["lead_id"]
            transcript = []
            for message in messages:
                reply = client.post("/api/chat", json={"lead_id": lead_id, "message": message})
                if reply.status_code != 200:
                    transcript.append({"message": message, "error": reply.status_code})
                    continue
                body = reply.json()
                transcript.append(
                    {
                        "message": message,
                        "reply": body["reply"],
                        "tools": [call["name"] for call in body.get("tool_calls", [])],
                    }
                )
            detail = client.get(f"/api/leads/{lead_id}").json()
            results.append(
                {
                    "scenario": key,
                    "lead_id": lead_id,
                    "stage": detail["stage"],
                    "escalations": len(detail.get("escalations", [])),
                    "bookings": len(detail.get("bookings", [])),
                    "turns": transcript,
                }
            )
            print(
                f"{key:<11} lead #{lead_id:<4} stage={detail['stage']:<18} bookings={len(detail.get('bookings', []))}"
            )

    print("\nTranscripts (first reply per scenario):")
    for result in results:
        first = next((turn for turn in result["turns"] if "reply" in turn), None)
        if first:
            print(f"\n[{result['scenario']}] {first['message']}\n  → {first['reply'][:220]}")
    print("\nNow regenerate the report: python -m scripts.generate_sample_report")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
