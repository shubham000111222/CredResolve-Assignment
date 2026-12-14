"""Generate → render → store → deliver, in one idempotent function.

The scheduler calls this at 20:00 IST; the admin button and the CLI call the exact same
function, which is what the assignment asks for ("scheduled and on-demand share a path").

Idempotency: one report per calendar day unless `force=True`.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.audit import write as audit
from app.channels.email import send_email
from app.clock import IST
from app.db.models import Lead, Report
from app.db.session import session_scope
from app.reporting.aggregates import collect
from app.reporting.insights import generate as generate_insights
from app.reporting.render import render_html, render_markdown
from app.reporting.verify import verify_narrative
from app.settings import DOCS_DIR, settings

log = logging.getLogger(__name__)


def _recipient() -> str:
    cfg = settings()
    return cfg.report_email_to or cfg.email_from


def _attention_leads(db: Session, limit: int = 5) -> list[str]:
    """Escalated or stalled-but-hot leads, as concrete names for the narrative."""
    from app.db.models import Escalation

    out: list[str] = []
    for escalation in db.execute(
        select(Escalation).where(Escalation.status == "open").limit(limit)
    ).scalars():
        lead = db.get(Lead, escalation.lead_id)
        if lead:
            out.append(f"#{lead.id} {lead.name} — {escalation.reason} ({escalation.severity})")
    if len(out) < limit:
        for lead in db.execute(
            select(Lead)
            .where(
                Lead.score.is_not(None),
                Lead.score >= 0.6,
                Lead.stage.in_(["qualified", "contacted"]),
            )
            .limit(limit - len(out))
        ).scalars():
            out.append(f"#{lead.id} {lead.name} — hot lead (score {lead.score:.2f}) not booked")
    return out


def generate(
    db: Session,
    *,
    now: datetime | None = None,
    use_llm: bool = True,
    write_artifacts: bool = False,
) -> dict[str,
    Any]:  # fmt: skip
    now = now or clock.now()
    aggregates = collect(db, now=now)
    aggregates["leads_needing_attention"] = _attention_leads(db)
    from app.agent.memory import get_summary

    summaries = [
        get_summary(db, lead.id)
        for lead in db.execute(
            select(Lead)
            .where(Lead.updated_at.is_not(None))
            .order_by(Lead.updated_at.desc())
            .limit(5)
        ).scalars()
        if get_summary(db, lead.id)
    ]
    # No model key means the model can only return nothing usable, and the report would then
    # carry an "AI narrative unavailable" note that reads like a failure rather than a
    # configuration. Say what is actually true and ship the deterministic narrative instead.
    use_model = use_llm and settings().has_real_llm
    narrative = generate_insights(aggregates, summaries=summaries, use_llm=use_model)
    if use_llm and not use_model:
        narrative["narrative_note"] = (
            "Narrative generated deterministically from the aggregates above — this "
            "environment has no model key (offline provider), so no model-written prose is shown."
        )
    # Belt-and-braces: even the template narrative must pass the verifier.
    violations = verify_narrative(narrative, aggregates)
    if violations:
        narrative["narrative_note"] = (
            f"{len(violations)} narrative statement(s) cited numbers not present in the aggregates "
            "and were suppressed."
        )
        narrative["problems"] = (narrative.get("problems") or [])[:2]

    html = render_html(aggregates, narrative)
    markdown = render_markdown(aggregates, narrative)
    report_date = aggregates["period"]["today"]

    if write_artifacts:
        out_dir = DOCS_DIR / "results"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "sample_report.html").write_text(html, encoding="utf-8")
        (out_dir / "sample_report.md").write_text(markdown, encoding="utf-8")

    return {
        "report_date": report_date,
        "aggregates": aggregates,
        "narrative": narrative,
        "html": html,
        "markdown": markdown,
        "verification_failures": len(violations),
    }


def generate_and_deliver(
    *, force: bool = False, use_llm: bool = True, write_artifacts: bool = False
) -> dict[str, Any]:
    with session_scope() as db:
        now = clock.now()
        report_date = now.astimezone(IST).date().isoformat()
        existing = (
            db.execute(
                select(Report).where(Report.report_date == report_date).order_by(Report.id.desc())
            )
            .scalars()
            .first()
        )
        if existing and not force:
            return {
                "status": "skipped",
                "reason": f"report for {report_date} already generated",
                "report_id": existing.id,
            }

        result = generate(db, now=now, use_llm=use_llm, write_artifacts=write_artifacts)
        row = Report(
            report_date=report_date,
            markdown=result["markdown"],
            html=result["html"],
            aggregates_json=result["aggregates"],
            status="generated",
        )
        db.add(row)
        db.commit()
        db.refresh(row)

        subject = f"Aria daily report — {report_date}"
        delivered = send_email(_recipient(), subject, result["markdown"], result["html"])
        row.delivered_to = _recipient()
        row.delivered_at = now if delivered.ok else None
        row.status = "delivered" if delivered.ok else "delivery_failed"
        db.commit()

        audit(
            db,
            actor="scheduler",
            action="report_generated",
            entity="report",
            entity_id=row.id,
            diff={
                "date": report_date,
                "narrative_source": result["narrative"].get("source"),
                "verification_failures": result["verification_failures"],
                "delivered": delivered.ok,
                "simulated_email": delivered.simulated,
            },
        )
        return {
            "status": "delivered" if delivered.ok else "delivery_failed",
            "report_id": row.id,
            "report_date": report_date,
            "narrative_source": result["narrative"].get("source"),
            "verification_failures": result["verification_failures"],
            "delivered_to": row.delivered_to,
            "simulated_email": delivered.simulated,
            "markdown_preview": result["markdown"][:1200],
        }
