"""Markdown-aware chunker.

WHY heading-aware chunks: retrieval quality is mostly chunk quality. Keeping a
section intact means the agent gets a self-contained answer ("Charging at home →
How long does charging take"), and every chunk can cite a human-readable source
(`charging-at-home.md#how-long-does-charging-take`) which the UI shows to reviewers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARS = 900
OVERLAP = 120

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$")


@dataclass(frozen=True)
class Chunk:
    doc: str
    section: str
    text: str
    source_id: str


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def _split_long(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP) -> list[str]:
    """Split on paragraph boundaries, then hard-wrap very long paragraphs."""
    if len(text) <= max_chars:
        return [text]
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    parts: list[str] = []
    buf = ""
    for para in paragraphs:
        if len(para) > max_chars:
            # A single oversized paragraph (tables, long lists): hard-split with overlap.
            if buf:
                parts.append(buf)
                buf = ""
            start = 0
            while start < len(para):
                parts.append(para[start : start + max_chars])
                start += max_chars - overlap
            continue
        if len(buf) + len(para) + 2 <= max_chars:
            buf = f"{buf}\n\n{para}" if buf else para
        else:
            if buf:
                parts.append(buf)
            buf = para
    if buf:
        parts.append(buf)
    # Invariant relied on by the embedder/tests: never exceed max_chars.
    return [p[:max_chars] for p in parts]


def chunk_markdown(doc_name: str, content: str) -> list[Chunk]:
    """Split one markdown document into section-level chunks."""
    chunks: list[Chunk] = []
    title = doc_name.replace(".md", "")
    section = title
    buffer: list[str] = []

    def flush() -> None:
        text = "\n".join(buffer).strip()
        if len(text) < 40:  # headings with no body are useless
            return
        for i, piece in enumerate(_split_long(text)):
            suffix = f"#{i}" if i else ""
            chunks.append(
                Chunk(
                    doc=doc_name,
                    section=section,
                    text=piece,
                    source_id=f"{doc_name}#{_slug(section)}{suffix}",
                )
            )

    for line in content.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            flush()
            buffer = []
            section = match.group(2).strip()
        else:
            buffer.append(line)
    flush()
    return chunks


def chunk_documents(docs: dict[str, str]) -> list[Chunk]:
    out: list[Chunk] = []
    for name, content in sorted(docs.items()):
        out.extend(chunk_markdown(name, content))
    return out
