"""Analysis pipeline: heuristics + persistence (LLM path is exercised elsewhere)."""

from __future__ import annotations

from app.analysis import heuristics
from app.analysis.analyzer import analyse, maybe_plan_followup
from app.db.models import Conversation, LeadFact, Objection


def test_heuristics_extract_known_facts():
    facts = {
        f.key: f.value
        for f in heuristics.extract_facts("I ride 30 km a day and my budget is 1 lakh")
    }
    assert facts["daily_km"] == "30 km"
    assert facts["budget_inr"].replace(",", "").startswith("₹100000")


def test_heuristics_classify_price_objection_not_sentiment():
    assert "price" in heuristics.detect_objections("1.25 lakh is too expensive for me")
    text, score = heuristics.score_sentiment("1.25 lakh is too expensive for me")
    assert text != "negative", "a price objection is not a bad mood"
    assert -1 <= score <= 1


def test_heuristics_detect_competitor_and_charging_objections():
    categories = heuristics.detect_objections("Ola gives more range and I can't charge at home")
    assert "competitor" in categories
    assert "charging" in categories


def test_analysis_persists_facts_objections_and_score(db, make_lead):
    lead = make_lead()
    conversation = Conversation(lead_id=lead.id, channel="web_chat")
    db.add(conversation)
    db.commit()

    from app.db.models import Message

    db.add(
        Message(
            conversation_id=conversation.id,
            lead_id=lead.id,
            channel="web_chat",
            direction="inbound",
            text="I ride about 45 km a day and my budget is 1 lakh. The range worries me.",
        )
    )
    db.commit()

    analyse(db, lead, conversation, use_llm=False)
    db.refresh(lead)

    facts = {f.key: f.value for f in db.query(LeadFact).filter_by(lead_id=lead.id)}
    assert facts.get("daily_km") in {"45 km", "45"}
    categories = {o.category for o in db.query(Objection).filter_by(lead_id=lead.id)}
    assert "range" in categories
    assert lead.disposition in {"Interested-Follow-up", "Qualified", "Needs Human", "Not Qualified"}
    assert lead.score is not None and 0 <= lead.score <= 1


def test_analysis_marks_opted_out_lead_regardless_of_text(db, make_lead):
    lead = make_lead()
    lead.do_not_contact = True
    lead.stage = "opted_out"
    db.commit()
    conversation = Conversation(lead_id=lead.id, channel="web_chat")
    db.add(conversation)
    db.commit()
    from app.db.models import Message

    db.add(
        Message(
            conversation_id=conversation.id,
            lead_id=lead.id,
            channel="web_chat",
            direction="inbound",
            text="Actually I changed my mind, tell me more about the 450X",
        )
    )
    db.commit()

    result = analyse(db, lead, conversation, use_llm=False)
    assert result.disposition == "Opted Out"
    assert result.loss_reason == "opted_out"


def test_maybe_plan_followup_creates_pending_row(db, make_lead):
    from datetime import timedelta

    from app import clock
    from app.db.models import FollowUp, Message

    lead = make_lead(stage="qualified", status="qualified")
    conversation = Conversation(lead_id=lead.id, channel="web_chat")
    db.add(conversation)
    db.commit()
    message = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        channel="web_chat",
        direction="inbound",
        text="What's the range of the 450X?",
        created_at=clock.now() - timedelta(hours=30),
    )
    db.add(message)
    db.commit()
    from app.scoring.predict import refresh_lead_score

    refresh_lead_score(db, lead)

    maybe_plan_followup(db, lead)
    followups = db.query(FollowUp).filter_by(lead_id=lead.id).all()
    assert len(followups) == 1
    assert followups[0].status in {"pending", "cancelled"}
    assert followups[0].channel in {"whatsapp", "email", "call", "web_chat"}
