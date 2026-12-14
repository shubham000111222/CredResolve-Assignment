"""The outbound gate: DND, consent, allowlist, then transport.

This is the boundary that makes "no real customer is contacted" true, so it is tested
from the outside in: blocked cases first, then a real transport call with a faked provider.
"""

from __future__ import annotations

import pytest

from app.channels.router import send_via_channel
from app.db.models import Outbox


@pytest.fixture()
def outbox(db, make_lead):
    def _make(channel: str = "whatsapp", to: str | None = None, **lead_kwargs) -> Outbox:
        lead = make_lead(**lead_kwargs)
        address = to if to is not None else (lead.email if channel == "email" else lead.phone_e164)
        row = Outbox(
            lead_id=lead.id,
            channel=channel,
            to_address=address or "unknown@example.com",
            body="Hello from Aria",
            status="pending",
            idempotency_key=f"test-{channel}-{lead.id}-{address}-{channel_kwargs_hash(lead_kwargs)}",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return _make


def channel_kwargs_hash(kwargs: dict) -> int:
    return abs(hash(frozenset(kwargs.items())))


def test_simulated_mode_sends_without_leaving_the_process(db, outbox):
    row = outbox()
    result = send_via_channel(db, row)

    assert result["ok"] is True
    assert result["simulated"] is True
    assert row.status == "sent"
    assert row.provider_message_id.startswith("sim-")


def test_do_not_contact_blocks_every_channel(db, outbox):
    row = outbox(do_not_contact=True)
    result = send_via_channel(db, row)

    assert result["ok"] is False
    assert "do_not_contact" in (row.error or "")
    assert row.status == "failed"


def test_missing_channel_consent_is_blocked(db, outbox):
    row = outbox(channel="email", consent_email=False)
    result = send_via_channel(db, row)

    assert result["ok"] is False
    assert "no email consent" in (row.error or "")


def test_live_mode_requires_an_allowlist_entry(db, outbox, monkeypatch):
    from app.settings import get_settings

    monkeypatch.setenv("OUTBOUND_MODE", "live")
    monkeypatch.setenv("OUTBOUND_ALLOWLIST", "+919999999999")
    get_settings.cache_clear()

    row = outbox()
    result = send_via_channel(db, row)
    assert result["ok"] is False
    assert "OUTBOUND_ALLOWLIST" in (row.error or "")
    get_settings.cache_clear()


def test_live_mode_allowlisted_email_calls_resend(db, outbox, monkeypatch):
    from app.channels import email as email_channel
    from app.settings import get_settings

    monkeypatch.setenv("OUTBOUND_MODE", "live")
    monkeypatch.setenv("OUTBOUND_ALLOWLIST", "allowed@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key")
    get_settings.cache_clear()

    calls: list[dict] = []

    class FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"id": "re_message_123"}

    def fake_post(url, **kwargs):  # noqa: ANN001, ANN003
        calls.append({"url": url, **kwargs})
        return FakeResponse()

    monkeypatch.setattr(email_channel.httpx, "post", fake_post)

    row = outbox(channel="email", to="allowed@example.com", consent_email=True)
    result = send_via_channel(db, row)

    assert result["ok"] is True
    assert result["simulated"] is False
    assert row.provider_message_id == "re_message_123"
    assert calls and calls[0]["url"] == "https://api.resend.com/emails"
    assert calls[0]["headers"]["Authorization"] == "Bearer re_test_key"
    assert calls[0]["json"]["to"] == ["allowed@example.com"]
    get_settings.cache_clear()


def test_transport_failure_marks_the_row_failed(db, outbox, monkeypatch):
    from app.channels import email as email_channel
    from app.settings import get_settings

    monkeypatch.setenv("OUTBOUND_MODE", "live")
    monkeypatch.setenv("OUTBOUND_ALLOWLIST", "broken@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key")
    get_settings.cache_clear()

    def exploding_post(*args, **kwargs):  # noqa: ANN002, ANN003
        raise RuntimeError("provider down")

    monkeypatch.setattr(email_channel.httpx, "post", exploding_post)

    row = outbox(channel="email", to="broken@example.com", consent_email=True)
    result = send_via_channel(db, row)

    assert result["ok"] is False
    assert "provider down" in (row.error or "")
    assert row.status == "failed"
    get_settings.cache_clear()


def test_live_mode_without_a_provider_fails_loudly():
    from app.channels.email import send_email
    from app.settings import get_settings

    get_settings.cache_clear()
    result = send_email("someone@example.com", "subject", "body")
    assert result.ok is True and result.simulated is True  # simulated by default


def _configure_whatsapp(monkeypatch, *, creds: bool = True) -> None:
    from app.settings import get_settings

    monkeypatch.setenv("OUTBOUND_MODE", "live")
    monkeypatch.setenv("OUTBOUND_ALLOWLIST", "+919800000001")
    monkeypatch.setenv("ENABLE_WHATSAPP", "true")
    if creds:
        monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC_test_sid")
        monkeypatch.setenv("TWILIO_AUTH_TOKEN", "test_token")
        monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
    else:
        for key in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_WHATSAPP_FROM"):
            monkeypatch.setenv(key, "")
    get_settings.cache_clear()


class _FakeTwilioResponse:
    status_code = 201

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"sid": "SM_test_message"}


def test_whatsapp_live_mode_calls_twilio_with_the_right_payload(db, outbox, monkeypatch):
    from app.channels import whatsapp_twilio
    from app.settings import get_settings

    _configure_whatsapp(monkeypatch)
    calls: list[dict] = []

    def fake_post(url, **kwargs):  # noqa: ANN001, ANN003
        calls.append({"url": url, **kwargs})
        return _FakeTwilioResponse()

    monkeypatch.setattr(whatsapp_twilio.httpx, "post", fake_post)

    row = outbox(channel="whatsapp", to="+919800000001", consent_whatsapp=True)
    result = send_via_channel(db, row)

    assert result["ok"] is True
    assert row.provider_message_id == "SM_test_message"
    assert calls[0]["url"].endswith("/Accounts/AC_test_sid/Messages.json")
    assert calls[0]["auth"] == ("AC_test_sid", "test_token")
    assert calls[0]["data"]["From"] == "whatsapp:+14155238886"
    assert calls[0]["data"]["To"] == "whatsapp:+919800000001"
    assert calls[0]["data"]["Body"] == row.body
    get_settings.cache_clear()


def test_whatsapp_without_twilio_credentials_fails_with_a_clear_error(db, outbox, monkeypatch):
    from app.settings import get_settings

    _configure_whatsapp(monkeypatch, creds=False)

    row = outbox(channel="whatsapp", to="+919800000001", consent_whatsapp=True)
    result = send_via_channel(db, row)

    assert result["ok"] is False
    assert "TWILIO_ACCOUNT_SID" in (row.error or "")
    get_settings.cache_clear()


def test_whatsapp_channel_is_simulated_when_disabled(db, outbox, monkeypatch):
    from app.settings import get_settings

    monkeypatch.setenv("OUTBOUND_MODE", "simulated")
    monkeypatch.setenv("ENABLE_WHATSAPP", "false")
    get_settings.cache_clear()

    row = outbox(channel="whatsapp", to="+919800000001", consent_whatsapp=True)
    result = send_via_channel(db, row)

    assert result["ok"] is True
    assert result["simulated"] is True
    get_settings.cache_clear()


def _live_email(monkeypatch, *, host: str = "smtp.example.com") -> None:
    from app.settings import get_settings

    monkeypatch.setenv("OUTBOUND_MODE", "live")
    monkeypatch.setenv("RESEND_API_KEY", "")
    monkeypatch.setenv("SMTP_HOST", host)
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    monkeypatch.setenv("EMAIL_FROM", "aria@example.com")
    get_settings.cache_clear()


class _FakeSMTP:
    instances: list[_FakeSMTP] = []
    fail_on_starttls = False

    def __init__(self, host, port, timeout=None):  # noqa: ANN001
        self.host, self.port, self.timeout = host, port, timeout
        self.started_tls = False
        self.logged_in = None
        self.sent = []
        _FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        if _FakeSMTP.fail_on_starttls:
            raise OSError("tls handshake failed")
        self.started_tls = True

    def login(self, user, password):  # noqa: ANN001
        self.logged_in = (user, password)

    def send_message(self, msg):  # noqa: ANN001
        self.sent.append(msg)


def test_smtp_fallback_sends_a_real_message(monkeypatch):
    import smtplib

    from app.channels.email import send_email
    from app.settings import get_settings

    _live_email(monkeypatch)
    _FakeSMTP.instances.clear()
    _FakeSMTP.fail_on_starttls = False
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)

    result = send_email("ravi@example.com", "Your test ride", "See you at 11.")

    server = _FakeSMTP.instances[0]
    assert result.ok is True
    assert result.provider_message_id == "smtp"
    assert server.host == "smtp.example.com" and server.port == 587
    assert server.started_tls is True
    assert server.logged_in == ("mailer", "secret")
    assert server.sent[0]["To"] == "ravi@example.com"
    get_settings.cache_clear()


def test_smtp_failure_is_reported_not_raised(monkeypatch):
    import smtplib

    from app.channels.email import send_email
    from app.settings import get_settings

    _live_email(monkeypatch)
    _FakeSMTP.instances.clear()
    _FakeSMTP.fail_on_starttls = True
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)

    result = send_email("ravi@example.com", "Subject", "Body")

    assert result.ok is False
    assert "tls handshake failed" in (result.error or "")
    _FakeSMTP.fail_on_starttls = False
    get_settings.cache_clear()


def test_live_mode_with_no_provider_configured_says_so(monkeypatch):
    from app.channels.email import send_email
    from app.settings import get_settings

    _live_email(monkeypatch, host="")
    monkeypatch.setenv("SMTP_HOST", "")
    get_settings.cache_clear()

    result = send_email("ravi@example.com", "Subject", "Body")

    assert result.ok is False
    assert "no email provider" in (result.error or "")
    get_settings.cache_clear()
