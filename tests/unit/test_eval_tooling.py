"""The evaluation harness is code too: if it is wrong, every number it prints is wrong."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


# --- golden QA set ----------------------------------------------------------


def _cases() -> list[dict]:
    lines = (ROOT / "eval" / "golden_qa.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_the_golden_set_is_big_enough_and_well_formed() -> None:
    cases = _cases()

    assert len(cases) >= 50
    assert len({case["id"] for case in cases}) == len(cases), "every case needs a unique id"
    for case in cases:
        assert case["question"].strip()
        assert case["expect_any"], f"{case['id']} has nothing to match on"
        assert case["source"]


def test_every_expected_number_still_exists_in_the_catalogue() -> None:
    """A price change must fail here, not silently invalidate 50 evals."""
    catalogue = (ROOT / "data" / "catalog.json").read_text(encoding="utf-8")
    for case in _cases():
        if not case["source"].startswith("catalog:"):
            continue
        for needle in case["expect_any"]:
            assert striker(needle) in striker(catalogue), f"{case['id']}: {needle} not in catalogue"


def striker(value: str) -> str:
    """Compare digits only: ₹1,48,998 / 148998 / 1_48_998 are the same fact."""
    return "".join(ch for ch in str(value) if ch.isdigit())


# --- retrieval query expansion ---------------------------------------------


@pytest.mark.parametrize(
    ("question", "canonical"),
    [
        ("Can I charge it in my apartment society?", "charging"),
        ("How much will servicing cost per year?", "service"),
        ("Is the TVS iQube better for city riding?", "competitor"),
        ("What is the resale value after three years?", "resale"),
    ],
)
def test_expansion_adds_the_domain_term_the_kb_uses(question: str, canonical: str) -> None:
    from app.rag.retriever import expand_query

    expanded = expand_query(question)

    assert question in expanded, "the customer's own words must survive expansion"
    assert canonical in expanded


def test_expansion_leaves_unrelated_questions_alone() -> None:
    from app.rag.retriever import expand_query

    assert expand_query("Do I need a licence for the test ride?") == (
        "Do I need a licence for the test ride?"
    )


# --- before/after comparison ------------------------------------------------


def test_comparison_separates_fixed_regressed_and_still_missing() -> None:
    from eval.compare import compare_retrieval

    def row(question: str, top1: bool) -> dict:
        return {"question": question, "top1": top1}

    before = {
        "top1_accuracy": 50.0,
        "top3_accuracy": 100.0,
        "results": [
            row("fixed", False),
            row("broke", True),
            row("same-miss", False),
        ],
    }
    after = {
        "top1_accuracy": 50.0,
        "top3_accuracy": 100.0,
        "results": [
            row("fixed", True),
            row("broke", False),
            row("same-miss", False),
        ],
    }

    result = compare_retrieval(before, after)

    assert result["fixed"] == ["fixed"]
    assert result["broke"] == ["broke"]
    assert result["still_missing"] == ["same-miss"]


def test_the_published_comparison_is_a_real_one() -> None:
    report = ROOT / "docs" / "results" / "eval_before_after.md"
    if not report.exists():  # pragma: no cover - artefact may be regenerated
        pytest.skip("comparison artefact not generated")
    text = report.read_text(encoding="utf-8")
    assert "Before" in text and "After" in text
    assert "Regressed" in text


# --- judge ----------------------------------------------------------------


def test_rubric_weights_sum_to_one() -> None:
    from eval.judge import load_rubric

    rubric = load_rubric()
    total = sum(dim["weight"] for dim in rubric["dimensions"])

    assert abs(total - 1.0) < 1e-9, "weights must be a real distribution"
    assert rubric["hard_fails"], "a rubric without hard fails cannot enforce compliance"


def test_weighted_score_refuses_an_incomplete_judgement() -> None:
    from eval.judge import load_rubric, weighted_score

    rubric = load_rubric()

    assert weighted_score(rubric, {}) is None
    complete = {dim["id"]: 5 for dim in rubric["dimensions"]}
    assert weighted_score(rubric, complete) == 5.0


def test_kappa_needs_labels_and_rewards_agreement() -> None:
    from eval.judge import agreement

    assert agreement([])["status"] == "not_run"
    strong = agreement([(5, 5), (4, 4), (3, 3), (5, 4), (4, 5), (2, 2)])
    weak = agreement([(5, 1), (4, 1), (3, 1), (2, 1)])

    assert strong["cohens_kappa"] > weak["cohens_kappa"]
