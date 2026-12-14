"""Embeddings with a deterministic offline fallback.

WHY: the demo and CI must work with no API key and no network, but production
should use a real embedding model. `text-embedding-3-small` is the default when a
key exists; otherwise `HashVectorizer` (hashing n-grams) gives usable lexical
similarity for a KB of this size. The retriever always keeps a keyword path, so an
embedding outage degrades recall rather than breaking the agent.
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Protocol

import numpy as np

from app.settings import settings

log = logging.getLogger(__name__)

DIM = 384


class EmbeddingUnavailable(RuntimeError):
    """Raised when the configured provider cannot embed (used by chaos tests)."""


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> np.ndarray: ...


_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


class HashVectorizer:
    """Signed hashing of word unigrams + character 4-grams, L2-normalised.

    This is not a semantic model. It is a *deterministic* lexical embedder that is
    good enough to rank KB chunks for a small corpus, and it makes tests repeatable.
    """

    name = "hash-embedder-v1"
    dim = DIM

    def _one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        tokens = tokenize(text)
        features: list[str] = list(tokens)
        for tok in tokens:
            if len(tok) >= 4:
                features.extend(tok[i : i + 4] for i in range(len(tok) - 3))
        for feat in features:
            digest = hashlib.blake2b(feat.encode(), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.vstack([self._one(t) for t in texts]) if texts else np.zeros((0, self.dim))


class OpenAIEmbedder:
    """Real provider. Imported lazily so the offline path never needs the SDK."""

    def __init__(self, model: str) -> None:
        self.name = model
        self.dim = 1536
        from openai import OpenAI

        self._client = OpenAI(api_key=settings().openai_api_key, timeout=15, max_retries=1)

    def embed(self, texts: list[str]) -> np.ndarray:
        try:
            resp = self._client.embeddings.create(model=self.name, input=texts)
            return np.array([item.embedding for item in resp.data], dtype=np.float32)
        except Exception as exc:  # pragma: no cover - network path
            raise EmbeddingUnavailable(str(exc)) from exc


_cache: dict[tuple[str, str], Embedder] = {}


def get_embedder() -> Embedder:
    """Resolve the embedder from settings, honouring the `embedding_down` chaos flag."""
    cfg = settings()
    if "embedding_down" in cfg.failures:
        raise EmbeddingUnavailable("failure injection: embedding_down")
    provider = cfg.embedding_provider.lower()
    key = (provider, cfg.embedding_model)
    if key not in _cache:
        if provider == "openai" and cfg.openai_api_key:
            _cache[key] = OpenAIEmbedder(cfg.embedding_model)
        else:
            if provider == "openai":
                log.warning("embedding_key_missing_falling_back_to_hash")
            _cache[key] = HashVectorizer()
    return _cache[key]


def cosine_scores(query: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    if matrix.size == 0:
        return np.zeros(0, dtype=np.float32)
    q = query / (np.linalg.norm(query) + 1e-9)
    m = matrix / (np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-9)
    return m @ q
