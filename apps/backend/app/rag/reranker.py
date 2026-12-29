"""
Target path: apps/backend/app/rag/reranker.py

Cross-Encoder Reranker — Final Precision Pass
================================================
Hybrid retrieval (hybrid_retriever.py) over-fetches ~10-20 candidates
optimized for RECALL (don't miss relevant chunks). This reranker re-scores
those candidates for PRECISION using a cross-encoder, which jointly encodes
(query, passage) pairs together — far more accurate than bi-encoder cosine
similarity (which encodes query and passage independently), at the cost of
being too slow to run over the full corpus. Running it only on the
already-filtered top ~20 candidates keeps latency low while meaningfully
improving final top-k precision.

Model: cross-encoder/ms-marco-MiniLM-L-6-v2
    - Small (~80MB), CPU-friendly, well-validated on MS MARCO passage ranking
    - Runs locally — no additional API cost or cloud dependency, consistent
      with the local-embeddings-first approach for this stack.
"""
from __future__ import annotations

from typing import List, Optional

import structlog

from app.rag.models import DocumentChunk, RetrievalResult

logger = structlog.get_logger(__name__)


class CrossEncoderReranker:
    """Reranks a candidate list of DocumentChunks by (query, passage) relevance."""

    name = "cross_encoder_ms_marco_minilm"

    def __init__(self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2") -> None:
        self._model_name = model_name
        self._model = None

    def _get_model(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder
            logger.info("loading_reranker_model", model=self._model_name)
            self._model = CrossEncoder(self._model_name)
        return self._model

    async def rerank(
        self,
        query: str,
        chunks: List[DocumentChunk],
        top_k: int = 5,
    ) -> List[DocumentChunk]:
        if not chunks:
            return []

        import asyncio

        model = self._get_model()
        pairs = [(query, c.content) for c in chunks]

        def _score():
            return model.predict(pairs).tolist()

        raw_scores = await asyncio.to_thread(_score)

        # Normalize cross-encoder logits to a 0..1 range via sigmoid for
        # consistent downstream confidence reporting (ms-marco-MiniLM-L-6-v2
        # outputs raw logits, not probabilities).
        import math
        for chunk, raw_score in zip(chunks, raw_scores):
            chunk.rerank_score = 1 / (1 + math.exp(-raw_score))

        reranked = sorted(chunks, key=lambda c: c.rerank_score, reverse=True)

        logger.info(
            "reranking_complete",
            query=query[:80],
            candidates=len(chunks),
            top_score=round(reranked[0].rerank_score, 3) if reranked else None,
        )
        return reranked[:top_k]


_reranker: Optional[CrossEncoderReranker] = None


def get_reranker() -> CrossEncoderReranker:
    global _reranker
    if _reranker is None:
        from app.core.config import settings
        model_name = getattr(settings, "RAG_RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
        _reranker = CrossEncoderReranker(model_name=model_name)
    return _reranker


async def retrieve_with_reranking(
    query: str,
    domain_filter: Optional[str] = None,
    product_filter: Optional[str] = None,
    top_k: int = 5,
    rerank_candidates: int = 15,
) -> RetrievalResult:
    """
    Full precision retrieval pipeline: hybrid (dense+sparse RRF fusion) ->
    cross-encoder rerank -> final top_k. This is the function RAGAgent
    should call instead of calling chroma_store.search() directly.
    """
    from app.rag.hybrid_retriever import get_hybrid_retriever

    hybrid = get_hybrid_retriever()
    hybrid_result = await hybrid.search(
        query=query,
        domain_filter=domain_filter,
        product_filter=product_filter,
        top_k=rerank_candidates,
    )

    if not hybrid_result.chunks:
        return hybrid_result

    reranker = get_reranker()
    reranked_chunks = await reranker.rerank(query, hybrid_result.chunks, top_k=top_k)

    hybrid_result.chunks = reranked_chunks
    hybrid_result.filters_applied["method"] = "hybrid_rrf_reranked"
    return hybrid_result
