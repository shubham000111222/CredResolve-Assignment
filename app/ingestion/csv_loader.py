"""CSV ingestion with quarantine.

Every rejected row keeps its reason so the dashboard can show *why* (the assignment
asks for a visible reason, not a silent drop). Duplicates update the existing lead's
consent/contact fields rather than creating a second one.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Lead
from app.ingestion.dedupe import find_duplicate
from app.ingestion.normalize import NormalizedLead, normalize_row


@dataclass
class IngestReport:
    accepted: int = 0
    updated: int = 0
    duplicates: int = 0
    quarantined: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "updated": self.updated,
            "duplicates": self.duplicates,
            "quarantined": self.quarantined,
            "attempted": self.accepted + self.updated + len(self.quarantined),
        }


def ingest_row(
    db: Session, raw: dict[str, Any], *, source: str, campaign: str | None = None
) -> tuple[str, Lead | NormalizedLead]:
    """Insert, update an existing lead, or return a quarantine reason."""
    normalized = normalize_row(raw, source=source)
    if not normalized.valid:
        return "quarantined", normalized

    duplicate, matched_on = find_duplicate(
        db, phone_e164=normalized.phone_e164, email=normalized.email
    )
    if duplicate:
        changed = False
        for flag in ("consent_whatsapp", "consent_email", "consent_call"):
            if getattr(normalized, flag) and not getattr(duplicate, flag):
                setattr(duplicate, flag, True)
                changed = True
        if normalized.consent_source and not duplicate.consent_source:
            duplicate.consent_source = normalized.consent_source
            duplicate.consent_timestamp = normalized.consent_timestamp
            changed = True
        if duplicate.do_not_contact and not normalized.do_not_contact:
            pass  # DND is sticky: a fresh form submission does not undo an opt-out
        db.commit()
        return ("updated" if changed else "duplicate"), duplicate

    lead = Lead(
        external_id=normalized.external_id,
        name=normalized.name,
        phone_e164=normalized.phone_e164,
        email=normalized.email,
        city=normalized.city,
        language=normalized.language,
        source=source,
        campaign=campaign,
        preferred_channel=normalized.preferred_channel,
        consent_whatsapp=normalized.consent_whatsapp,
        consent_email=normalized.consent_email,
        consent_call=normalized.consent_call,
        consent_source=normalized.consent_source,
        consent_timestamp=normalized.consent_timestamp,
        do_not_contact=normalized.do_not_contact,
        status="new",
        stage="ingested",
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return "accepted", lead


def ingest_csv(
    db: Session,
    content: str,
    *,
    source: str,
    campaign: str | None = None,
    limit: int | None = None,
) -> IngestReport:
    report = IngestReport()
    reader = csv.DictReader(io.StringIO(content))
    for index, row in enumerate(reader):
        if limit is not None and index >= limit:
            break
        outcome, payload = ingest_row(db, row, source=source, campaign=campaign)
        if outcome == "accepted":
            report.accepted += 1
        elif outcome == "updated":
            report.updated += 1
            report.duplicates += 1
        elif outcome == "duplicate":
            report.duplicates += 1
        else:
            normalized = payload
            assert isinstance(normalized, NormalizedLead)
            report.quarantined.append(
                {
                    "row": {k: v for k, v in row.items() if k and "phone" not in k.lower()},
                    "reasons": normalized.issues,
                }
            )
    return report
