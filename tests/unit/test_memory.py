"""Memory + conflict detection tests."""

from __future__ import annotations

from app.agent.memory import (
    active_facts,
    cross_key_conflicts,
    record_fact,
    resolve_conflict,
    update_summary,
)


def test_fact_dedupe_and_confidence(db, make_lead):
    lead = make_lead()
    first = record_fact(db, lead.id, "daily_km", "30 km", confidence=0.8)
    assert first.status == "created"
    again = record_fact(db, lead.id, "daily_km", "30km", confidence=0.9)
    assert again.status == "duplicate"
    facts = [f for f in active_facts(db, lead.id) if f.key == "daily_km"]
    assert len(facts) == 1
    assert facts[0].confidence == 0.9


def test_conflicting_values_are_both_kept(db, make_lead):
    lead = make_lead()
    record_fact(db, lead.id, "budget_inr", "100000")
    write = record_fact(db, lead.id, "budget_inr", "150000")
    assert write.status == "conflicted"
    assert write.conflicts
    facts = [f for f in active_facts(db, lead.id) if f.key == "budget_inr"]
    assert len(facts) == 2
    assert all(f.status == "conflicted" for f in facts)


def test_cross_key_conflict_charging_vs_parking(db, make_lead):
    lead = make_lead()
    record_fact(db, lead.id, "charging_access", "at home")
    record_fact(db, lead.id, "parking", "no parking available")
    conflicts = cross_key_conflicts(db, lead.id)
    assert any("charging" in c for c in conflicts)


def test_budget_vs_product_price_conflict(db, make_lead):
    lead = make_lead()
    record_fact(db, lead.id, "budget_inr", "₹80,000")
    record_fact(db, lead.id, "product_interest", "ather-450x")
    conflicts = cross_key_conflicts(db, lead.id)
    assert any("budget" in c and "450X" in c for c in conflicts)


def test_resolve_conflict_retires_others(db, make_lead):
    lead = make_lead()
    record_fact(db, lead.id, "daily_km", "20")
    record_fact(db, lead.id, "daily_km", "60")
    retired = resolve_conflict(db, lead.id, "daily_km", "60")
    assert retired >= 1
    active = [f for f in active_facts(db, lead.id) if f.key == "daily_km"]
    assert [f.value for f in active] == ["60"]
    assert active[0].confidence >= 0.9


def test_low_confidence_fact_does_not_conflict(db, make_lead):
    lead = make_lead()
    record_fact(db, lead.id, "city", "Bengaluru")
    write = record_fact(db, lead.id, "city", "Pune", confidence=0.3)
    assert write.status == "created"


def test_summary_roundtrip(db, make_lead):
    lead = make_lead()
    update_summary(db, lead.id, "Wants a Rizta for school runs. Budget around 1.2L.")
    from app.agent.memory import get_summary

    assert "Rizta" in get_summary(db, lead.id)
