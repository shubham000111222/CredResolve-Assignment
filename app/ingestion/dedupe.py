"""Dedupe leads on the two identifiers that matter: phone and email.

We do not fuzzy-match names — "Rahul Sharma" and "Rahul S." are frequently different
people, and merging two customers is worse than two records. Phone/email matching is
exact-after-normalisation, plus a conservative fallback on the last 10 digits.
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Lead


def find_duplicate(
    db: Session, *, phone_e164: str | None, email: str | None
) -> tuple[Lead | None, str | None]:
    if phone_e164:
        lead = db.execute(select(Lead).where(Lead.phone_e164 == phone_e164)).scalar_one_or_none()
        if lead:
            return lead, "phone"
        digits = re.sub(r"\D", "", phone_e164)[-10:]
        for candidate in db.execute(select(Lead).where(Lead.phone_e164.is_not(None))).scalars():
            if re.sub(r"\D", "", candidate.phone_e164 or "")[-10:] == digits:
                return candidate, "phone_last10"
    if email:
        lead = db.execute(select(Lead).where(Lead.email == email.lower())).scalar_one_or_none()
        if lead:
            return lead, "email"
    return None, None
