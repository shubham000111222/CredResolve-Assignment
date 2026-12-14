"""Hybrid retriever: vector similarity + BM25-style keyword scoring.

WHY hybrid: the hash embedder (and even real embeddings, sometimes) miss exact
strings like "44.7" or "Rizta Z". Keyword scoring nails those; vectors handle
paraphrases ("can I charge it in my flat?"). We combine both and always expose the
`source_id` so the chat UI can show what the answer is grounded on.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, dataclass

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import KBChunk
from app.rag.embeddings import EmbeddingUnavailable, cosine_scores, get_embedder, tokenize

VECTOR_WEIGHT = 0.65
KEYWORD_WEIGHT = 0.35
# Curated priors: the objection-handling doc explains *how to think*, so for a factual
# question the underlying fact document should outrank it. This is a deliberate,
# documented ranking knob (docs/evaluation.md explains how it is tuned).
DOC_PRIORS = {
    "objection-handling-guidelines.md": 0.72,
    "what-we-never-promise.md": 0.88,
}
_STOP = {
    "the", "a", "an", "is", "are", "do", "does", "can", "i", "my", "to", "of", "in",
    "for", "and", "or", "it", "on", "at", "be", "will", "what", "how", "much", "many",
    "we", "you", "your", "with", "if", "me", "this", "that", "have", "has", "was",
}  # fmt: skip


# Query expansion. A customer says "how much will servicing cost"; the KB says "service".
# Expanding a handful of domain synonyms is cheap, deterministic and inspectable - unlike a
# learned rewriter, it cannot drift between runs. Measured effect: docs/results/
# eval_before_after.md.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "price": ("cost", "on road", "ex showroom", "kitna", "budget"),
    "range": ("mileage", "km", "how far", "chalti"),
    "charging": ("charge", "charger", "socket", "plug", "grid"),
    "warranty": ("guarantee", "battery life", "degradation", "cover"),
    "service": ("servicing", "repair", "maintenance", "centre", "center"),
    "subsidy": ("incentive", "fame", "rebate", "state scheme"),
    "resale": ("resell", "second hand", "used value", "depreciation"),
    "exchange": ("buyback", "old scooter", "trade in"),
    "booking": ("refund", "cancel", "booking amount", "token"),
    "competitor": ("ola", "iqube", "chetak", "s1", "compare", "versus", "vs"),
    "charging at home": ("apartment", "flat", "society", "parking"),
}


def expand_query(query: str) -> str:
    """Append the domain synonyms a customer's phrasing implies, never replacing it."""
    lowered = f" {query.lower()} "
    extra: list[str] = []
    for canonical, variants in SYNONYMS.items():
        if canonical in lowered or any(f" {variant} " in lowered for variant in variants):
            extra.append(canonical)
    return query if not extra else f"{query} {' '.join(dict.fromkeys(extra))}"


@dataclass
class RetrievedChunk:
    doc: str
    section: str
    text: str
    source_id: str
    score: float
    vector_score: float
    keyword_score: float

    def to_dict(self) -> dict:
        return asdict(self)


def _content_tokens(text: str) -> list[str]:
    return [t for t in tokenize(text) if t not in _STOP and len(t) > 1]


class BM25Lite:
    """Compact BM25 over a fixed corpus. k1/b at textbook defaults."""

    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = docs
        self.doc_len = [len(d) for d in docs]
        self.avg_len = (sum(self.doc_len) / len(docs)) if docs else 0.0
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        n = max(len(docs), 1)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self.tfs = [Counter(d) for d in docs]

    def scores(self, query: str) -> np.ndarray:
        terms = _content_tokens(query)
        out = np.zeros(len(self.docs), dtype=np.float32)
        for i, tf in enumerate(self.tfs):
            total = 0.0
            for term in terms:
                if term not in tf:
                    continue
                freq = tf[term]
                denom = freq + self.k1 * (
                    1 - self.b + self.b * (self.doc_len[i] / (self.avg_len or 1))
                )
                total += self.idf.get(term, 0.0) * (freq * (self.k1 + 1)) / denom
            out[i] = total
        return out


def _normalise(arr: np.ndarray) -> np.ndarray:
    if arr.size == 0:
        return arr
    hi = float(np.max(arr))
    if hi <= 0:
        return np.zeros_like(arr)
    return arr / hi


def retrieve(
    db: Session,
    query: str,
    *,
    k: int = 4,
    doc_filter: str | None = None,
    min_score: float = 0.05,
) -> list[RetrievedChunk]:
    """Return the top-k chunks for `query`, hybrid-scored and de-duplicated by section."""
    stmt = select(KBChunk)
    if doc_filter:
        stmt = stmt.where(KBChunk.doc.like(f"%{doc_filter}%"))
    rows = list(db.execute(stmt).scalars())
    if not rows or not query.strip():
        return []

    original = query
    query = expand_query(query)

    # --- keyword path (always available)
    bm = BM25Lite([_content_tokens(f"{r.section} {r.text}") for r in rows])
    kw = _normalise(bm.scores(query))
    # Title/heading matches are a strong signal in a curated KB: "what is the
    # resale value" should beat a paragraph that merely mentions resale.
    title_hits = _normalise(
        np.array(
            [
                float(len(set(_content_tokens(original)) & set(_content_tokens(r.section))))
                for r in rows
            ],
            dtype=np.float32,
        )
    )
    kw = _normalise(kw + 0.6 * title_hits)

    # --- vector path (degrades gracefully)
    vec = np.zeros(len(rows), dtype=np.float32)
    vector_ok = True
    emb_matrix = [r.embedding for r in rows]
    if all(e for e in emb_matrix):
        try:
            query_vec = get_embedder().embed([query])[0]
            vec = _normalise(cosine_scores(query_vec, np.array(emb_matrix, dtype=np.float32)))
        except EmbeddingUnavailable:
            vector_ok = False
    else:
        vector_ok = False

    combined = (
        VECTOR_WEIGHT * vec + KEYWORD_WEIGHT * kw
        if vector_ok
        else kw  # keyword-only mode; reported in the tool result metadata
    )
    prior = np.array([DOC_PRIORS.get(r.doc, 1.0) for r in rows], dtype=np.float32)
    combined = _normalise(combined * prior)

    order = np.argsort(-combined)[: max(k * 4, k)]
    results: list[RetrievedChunk] = []
    seen_sections: set[str] = set()
    per_doc: dict[str, int] = {}
    for idx in order:
        row = rows[int(idx)]
        if combined[int(idx)] < min_score:
            continue
        source_id = str((row.metadata_json or {}).get("source_id", row.section))
        if source_id in seen_sections:
            continue
        # Allow at most two sections from one document so a single verbose doc
        # cannot crowd out the rest of the answer.
        per_doc[row.doc] = per_doc.get(row.doc, 0) + 1
        if per_doc[row.doc] > 2:
            continue
        seen_sections.add(source_id)
        results.append(
            RetrievedChunk(
                doc=row.doc,
                section=row.section,
                text=row.text,
                source_id=source_id,
                score=round(float(combined[int(idx)]), 4),
                vector_score=round(float(vec[int(idx)]), 4),
                keyword_score=round(float(kw[int(idx)]), 4),
            )
        )
        if len(results) >= k:
            break
    return results
