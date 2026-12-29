"""
Target path: apps/backend/app/rag/embeddings.py

Embedding Provider — Real Vector Embeddings for RAG
====================================================
Replaces the hashed n-gram "fake dense vector" in vector_store.py with
actual OpenAI embeddings (text-embedding-3-small by default).

Design:
  - EmbeddingProvider is the abstraction agents/ingestion depend on
    (Dependency Inversion — matches the rest of the codebase's pattern).
  - Falls back to a deterministic local hash-based embedding ONLY if no
    API key is configured, so local/offline dev still works without
    silently pretending to be "real" (status is reported honestly).
  - Batches requests to control cost and respect rate limits.
"""
from __future__ import annotations

import hashlib
import math
import os
from typing import List, Optional

import structlog

logger = structlog.get_logger(__name__)


class EmbeddingProvider:
    """Abstract-ish embedding provider. Call `embed_texts` for batches,
    `embed_query` for a single query string."""

    name: str = "base"

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        raise NotImplementedError

    async def embed_query(self, text: str) -> List[float]:
        result = await self.embed_texts([text])
        return result[0]


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """
    Real embeddings via OpenAI's embeddings API.
    Model: text-embedding-3-small (1536 dims, cheap, strong quality)
    or text-embedding-3-large (3072 dims) if configured.
    """

    name = "openai"

    def __init__(self, api_key: str, model: str = "text-embedding-3-small") -> None:
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required for OpenAIEmbeddingProvider.")
        self._api_key = api_key
        self._model = model
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(api_key=self._api_key)
        return self._client

    async def embed_texts(self, texts: List[str], batch_size: int = 96) -> List[List[float]]:
        client = self._get_client()
        all_vectors: List[List[float]] = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = await client.embeddings.create(model=self._model, input=batch)
            vectors = [d.embedding for d in resp.data]
            all_vectors.extend(vectors)
            logger.info(
                "openai_embeddings_batch_complete",
                batch_start=i,
                batch_size=len(batch),
                model=self._model,
            )
        return all_vectors


class LocalHashEmbeddingProvider(EmbeddingProvider):
    """
    Deterministic offline fallback — NOT a real semantic embedding.
    Used only when no embedding API key is configured, so the system
    degrades gracefully instead of crashing. Honestly reports itself
    as "local_hash" (never disguised as "real").
    """

    name = "local_hash"

    def __init__(self, dim: int = 384) -> None:
        self._dim = dim

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        return [self._vectorize(t) for t in texts]

    def _vectorize(self, text: str) -> List[float]:
        import re

        vec = [0.0] * self._dim
        words = re.findall(r"\w+", text.lower())
        for i, w in enumerate(words):
            for n in range(2, min(5, len(w) + 1)):
                for j in range(len(w) - n + 1):
                    gram = w[j : j + n]
                    idx = int(hashlib.md5(gram.encode()).hexdigest(), 16) % self._dim
                    vec[idx] += 1.0 / (1.0 + 0.05 * i)
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


_provider: Optional[EmbeddingProvider] = None


def get_embedding_provider() -> EmbeddingProvider:
    """Factory honoring RAG_EMBEDDING_PROVIDER / RAG_EMBEDDING_MODEL settings."""
    global _provider
    if _provider is not None:
        return _provider

    from app.core.config import settings

    provider_name = getattr(settings, "RAG_EMBEDDING_PROVIDER", "openai").lower()
    model = getattr(settings, "RAG_EMBEDDING_MODEL", "text-embedding-3-small")

    if provider_name == "openai" and settings.OPENAI_API_KEY and not settings.OPENAI_API_KEY.startswith("sk-REPLACE"):
        _provider = OpenAIEmbeddingProvider(api_key=settings.OPENAI_API_KEY, model=model)
        logger.info("embedding_provider_selected", provider="openai", model=model)
    else:
        _provider = LocalHashEmbeddingProvider()
        logger.warning(
            "embedding_provider_fallback_local_hash",
            reason="OPENAI_API_KEY not configured — using non-semantic hash fallback. "
            "RAG retrieval quality will be degraded until a real API key is set.",
        )
    return _provider
