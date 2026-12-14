"""Knowledge-base retrieval tests (run offline with the hash embedder)."""

from __future__ import annotations

import pytest

from app.rag.chunker import chunk_markdown
from app.rag.indexer import load_kb_documents, reindex
from app.rag.retriever import retrieve


def test_chunker_splits_on_headings():
    md = (
        "# Title\n\n"
        + ("Intro text that is long enough to keep. " * 3)
        + "\n\n## Section A\n\n"
        + "word " * 400
    )
    chunks = chunk_markdown("doc.md", md)
    assert {c.section for c in chunks} >= {"Title", "Section A"}
    assert all(len(c.text) <= 1200 for c in chunks)
    assert all(c.source_id.startswith("doc.md#") for c in chunks)


def test_kb_has_all_documents():
    docs = load_kb_documents()
    assert len(docs) >= 12
    assert "objection-handling-guidelines.md" in docs
    assert "what-we-never-promise.md" in docs


@pytest.fixture()
def indexed(db):
    reindex(db)
    return db


@pytest.mark.parametrize(
    ("query", "expected_doc"),
    [
        ("how long does charging take at home", "charging-at-home.md"),
        ("what is the warranty on the battery", "warranty-battery.md"),
        ("do you have a service centre in my city", "service-network.md"),
        ("what is the emi for the 450x", "finance-emi.md"),
        ("how much range will i actually get", "range-real-world.md"),
        ("is the subsidy included in the price", "subsidy-faqs.md"),
        ("how do i book a test ride", "test-ride-process.md"),
        ("what is the resale value", "resale-value.md"),
        ("can i exchange my old scooter", "exchange.md"),
    ],
)
def test_retrieval_finds_the_right_doc(indexed, query, expected_doc):
    results = retrieve(indexed, query, k=3)
    assert results, f"no results for {query}"
    top_docs = [r.doc for r in results]
    assert expected_doc in top_docs, f"{query!r} -> {top_docs}"


def test_retrieval_returns_source_ids_and_scores(indexed):
    results = retrieve(indexed, "range anxiety with a pillion", k=2)
    assert results
    assert all(r.source_id and 0 <= r.score <= 1.5 for r in results)
    assert results == sorted(results, key=lambda r: -r.score)


def test_empty_query_and_filter(indexed):
    assert retrieve(indexed, "   ") == []
    filtered = retrieve(indexed, "charging", k=3, doc_filter="charging")
    assert filtered and all("charging" in r.doc for r in filtered)
