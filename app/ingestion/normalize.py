"""Normalisation: phone (E.164), email, city, consent.

Garbage in the CRM is the norm, not the exception: `098765 43210`, `+91-98765-43210`,
`9876543210`, `Rahul@Example.COM `. If we don't normalise before dedupe, the same
customer becomes three leads and gets three different pitches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.settings import business

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")
_DIGITS_RE = re.compile(r"\D")


@dataclass
class NormalizedLead:
    name: str | None = None
    phone_e164: str | None = None
    email: str | None = None
    city: str | None = None
    language: str = "en"
    preferred_channel: str | None = None
    external_id: str | None = None
    consent_whatsapp: bool = False
    consent_email: bool = False
    consent_call: bool = False
    consent_source: str | None = None
    consent_timestamp: datetime | None = None
    do_not_contact: bool = False
    issues: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return bool(self.phone_e164 or self.email)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "phone_e164": self.phone_e164,
            "email": self.email,
            "city": self.city,
            "language": self.language,
            "consent_whatsapp": self.consent_whatsapp,
            "consent_email": self.consent_email,
            "consent_call": self.consent_call,
            "consent_source": self.consent_source,
            "do_not_contact": self.do_not_contact,
            "issues": self.issues,
        }


def normalize_phone(raw: str | None, default_country: str = "91") -> str | None:
    """Return E.164 or None. Accepts common Indian formats and junk."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    # Treat values like 0000, 999, or 123 as junk before stripping.
    digits = _DIGITS_RE.sub("", text)
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0"):
        digits = digits.lstrip("0")
    if len(digits) == 10 and digits[0] in "6789":
        digits = default_country + digits
    elif len(digits) == 11 and digits.startswith("0"):
        digits = default_country + digits[1:]
    if len(digits) < 10 or len(digits) > 15:
        return None
    if len(set(digits)) <= 2:  # 0000000000, 9999999999
        return None
    return f"+{digits}"


def normalize_email(raw: str | None) -> str | None:
    if not raw:
        return None
    text = str(raw).strip().lower().replace(" ", "")
    return text if EMAIL_RE.match(text) else None


def normalize_city(raw: str | None) -> str | None:
    if not raw:
        return None
    cities = business()["test_ride"]["cities"]
    needle = re.sub(r"[^a-z]", "", str(raw).lower())
    for city in cities:
        if re.sub(r"[^a-z]", "", city.lower()) == needle:
            return city
    for city in cities:  # partial match: "bengaluru " / "bangalore"
        key = re.sub(r"[^a-z]", "", city.lower())
        if needle and (needle in key or key in needle):
            return city
    if needle in {"bangalore", "bengalooru"}:
        return "Bengaluru"
    if needle:
        return str(raw).strip().title()
    return None


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "t", "on"}


def normalize_row(row: dict[str, Any], *, source: str | None = None) -> NormalizedLead:
    """Map a raw CSV/webhook row to a NormalizedLead with explicit issues."""
    get = {str(k).strip().lower(): v for k, v in row.items()}.get
    lead = NormalizedLead(
        name=(str(get("name") or "").strip() or None),
        phone_e164=normalize_phone(get("phone") or get("phone_e164") or get("mobile")),
        email=normalize_email(get("email")),
        city=normalize_city(get("city")),
        language=(str(get("language") or "en").strip().lower()[:8] or "en"),
        preferred_channel=(str(get("preferred_channel") or "").strip().lower() or None),
        external_id=(str(get("external_id") or get("id") or "").strip() or None),
    )
    raw_phone = get("phone") or get("phone_e164") or get("mobile")
    if raw_phone and not lead.phone_e164:
        lead.issues.append(f"invalid phone: {raw_phone!r}")
    raw_email = get("email")
    if raw_email and not lead.email:
        lead.issues.append(f"invalid email: {raw_email!r}")

    consent_source = str(get("consent_source") or source or "").strip() or None
    claims = {
        "consent_whatsapp": _truthy(get("consent_whatsapp")),
        "consent_email": _truthy(get("consent_email")),
        "consent_call": _truthy(get("consent_call")),
    }
    if any(claims.values()) and consent_source:
        for key, value in claims.items():
            setattr(lead, key, value)
        lead.consent_source = consent_source
        lead.consent_timestamp = datetime.now()
    elif any(claims.values()):
        # Consent without provenance is not consent. Refuse to contact.
        lead.issues.append("consent claimed without consent_source — treated as no consent")
        lead.consent_source = None
    lead.do_not_contact = _truthy(get("do_not_contact")) or _truthy(get("dnd"))
    if not lead.valid:
        lead.issues.append("no valid phone or email")
    return lead
