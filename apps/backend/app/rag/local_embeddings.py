"""
Target path: apps/backend/app/rag/local_embeddings.py

Local Embedding Provider — sentence-transformers, zero cloud calls.
======================================================================
Replaces OpenAIEmbeddingProvider (from embeddings.py) as the default so
embeddings run fully locally — no API key, no per-token cost, no network
dependency. This implements the SAME EmbeddingProvider interface from
embeddings.py, so it's a drop-in swap via config (RAG_EMBEDDING_PROVIDER=local).

Model choice: BAAI/bge-small-en-v1.5
    - 384 dimensions, ~130MB, CPU-friendly (no GPU required)
    - Strong retrieval quality for its size (consistently top of MTEB
      small-model leaderboard for retrieval tasks)
    - Alternative: "sentence-transformers/all-MiniLM-L6-v2" (even smaller/
      faster, slightly lower retrieval quality) — swap via
      RAG_LOCAL_EMBEDDING_MODEL if you want faster cold starts.

BGE models recommend a query-side instruction prefix for asymmetric
retrieval (query vs. passage) — implemented below via `embed_query()`
using a different prefix than `embed_texts()` (passages), which
meaningfully improves retrieval accuracy over using identical embeddings
for both sides.
"""
from __future__ import annotations

from typing import List

import structlog

from app.rag.embeddings import EmbeddingProvider  # reuse the shared ABC

logger = structlog.get_logger(__name__)

# BGE's recommended query instruction for retrieval tasks (per model card).
# Passages are embedded WITHOUT this prefix — this asymmetry is intentional
# and is what gives BGE models their retrieval accuracy edge.
_BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class LocalSentenceTransformerProvider(EmbeddingProvider):
    """
    Fully local embedding provider using sentence-transformers.
    No network calls after the model is downloaded once (cached under
    ~/.cache/huggingface/ or wherever HF_HOME points).
    """

    name = "local_sentence_transformers"

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", device: str = "cpu") -> None:
        self._model_name = model_name
        self._device = device
        self._model = None

    def _get_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            logger.info("loading_local_embedding_model", model=self._model_name, device=self._device)
            self._model = SentenceTransformer(self._model_name, device=self._device)
        return self._model

    async def embed_texts(self, texts: List[str], batch_size: int = 64) -> List[List[float]]:
        """Embed passages/chunks (no query instruction prefix)."""
        import asyncio

        model = self._get_model()

        def _encode():
            vectors = model.encode(
                texts,
                batch_size=batch_size,
                normalize_embeddings=True,  # cosine similarity ready
                show_progress_bar=False,
            )
            return vectors.tolist()

        # sentence-transformers is sync/CPU-bound; run in a thread so it
        # doesn't block the FastAPI event loop during ingestion/query.
        return await asyncio.to_thread(_encode)

    async def embed_query(self, text: str) -> List[float]:
        """Embed a query with BGE's recommended instruction prefix for
        asymmetric retrieval (queries and passages embedded differently)."""
        prefixed = f"{_BGE_QUERY_INSTRUCTION}{text}"
        result = await self.embed_texts([prefixed])
        return result[0]


def get_local_embedding_provider() -> LocalSentenceTransformerProvider:
    """Factory honoring RAG_LOCAL_EMBEDDING_MODEL / RAG_EMBEDDING_DEVICE settings."""
    from app.core.config import settings

    model_name = getattr(settings, "RAG_LOCAL_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
    device = getattr(settings, "RAG_EMBEDDING_DEVICE", "cpu")
    return LocalSentenceTransformerProvider(model_name=model_name, device=device)
