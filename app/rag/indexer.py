"""KB indexer: markdown files -> embedded chunks in the database.

Run via `python -m scripts.reindex_kb` or the admin "Reindex KB" button. It is
idempotent: the whole table is replaced in one transaction, so a failed re-index
leaves the previous index intact until commit.
"""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.db.models import KBChunk
from app.db.session import session_scope
from app.rag.chunker import chunk_documents
from app.rag.embeddings import EmbeddingUnavailable, get_embedder
from app.settings import DATA_DIR

log = logging.getLogger(__name__)
KB_DIR = DATA_DIR / "kb"


def load_kb_documents(kb_dir: Path = KB_DIR) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(kb_dir.glob("*.md"))}


def reindex(db: Session | None = None, kb_dir: Path = KB_DIR) -> dict[str, int]:
    """Embed and persist the KB. Returns counts for the admin UI / CLI."""
    docs = load_kb_documents(kb_dir)
    if not docs:
        raise RuntimeError(f"No KB documents found in {kb_dir}")
    chunks = chunk_documents(docs)

    embedder = get_embedder()
    try:
        vectors = embedder.embed([f"{c.section}\n{c.text}" for c in chunks])
    except EmbeddingUnavailable as exc:
        # Fail loudly rather than writing null vectors: an empty index is a
        # silent quality regression and the retriever's keyword path is the
        # runtime fallback, not an indexing strategy.
        raise RuntimeError(f"Embedding provider unavailable: {exc}") from exc

    def _write(session: Session) -> int:
        session.execute(delete(KBChunk))
        session.add_all(
            [
                KBChunk(
                    doc=c.doc,
                    section=c.section,
                    text=c.text,
                    embedding=[float(x) for x in vectors[i]],
                    metadata_json={"source_id": c.source_id, "embedder": embedder.name},
                )
                for i, c in enumerate(chunks)
            ]
        )
        return len(chunks)

    if db is not None:
        written = _write(db)
        db.commit()
    else:
        with session_scope() as session:
            written = _write(session)

    stats = {"documents": len(docs), "chunks": written, "embedder": embedder.name}
    log.info("kb_reindexed", extra={"extra_fields": stats})
    return stats
