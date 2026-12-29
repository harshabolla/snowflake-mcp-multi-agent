"""
Target path: apps/backend/app/rag/hybrid_retriever.py

Hybrid Retrieval — Dense (embeddings) + Sparse (BM25) Fusion
===============================================================
Combines two complementary retrieval signals:
  - Dense (ChromaDB cosine similarity on BGE embeddings): captures semantic
    meaning even when exact words differ ("availability" ~ "days of supply").
  - Sparse (BM25): captures exact keyword/term matches that dense embeddings
    can under-weight (SKU codes, exact policy clause numbers, product names).

Fusion method: Reciprocal Rank Fusion (RRF) — combines two ranked lists
without needing to normalize incompatible score scales (cosine similarity
vs. BM25 score), which is the standard failure mode of naive score-averaging
hybrid search. RRF score for a document = sum over each ranking of
1 / (k + rank), where k=60 is the standard RRF constant from the original
paper (Cormack et al., 2009).

This module sits BETWEEN chroma_store.py (dense) and reranker.py (final
precision pass) in the retrieval pipeline:

    query
      ├──> dense search (chroma_store.py)      ──┐
      └──> sparse search (BM25, this file)     ──┤──> RRF fusion ──> reranker.py ──> top_k
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import structlog

from app.rag.models import DocumentChunk, RetrievalResult

logger = structlog.get_logger(__name__)

_RRF_K = 60  # standard constant from Cormack et al. 2009 reciprocal rank fusion
_TOKEN_RE = re.compile(r"\w+")


def _tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall(text.lower())


@dataclass
class BM25Index:
    """
    Minimal, dependency-light BM25 implementation (Okapi BM25) over the
    full chunk corpus. Rebuilt whenever new documents are ingested
    (`rebuild()`), kept in memory since corpus sizes for enterprise
    guideline/policy documents are typically small (thousands, not millions).
    """
    k1: float = 1.5
    b: float = 0.75
    doc_ids: List[str] = field(default_factory=list)
    doc_tokens: List[List[str]] = field(default_factory=list)
    doc_freqs: Dict[str, int] = field(default_factory=dict)  # term -> #docs containing it
    doc_len: List[int] = field(default_factory=list)
    avg_doc_len: float = 0.0
    chunks_by_id: Dict[str, DocumentChunk] = field(default_factory=dict)

    def rebuild(self, chunks: List[DocumentChunk]) -> None:
        self.doc_ids = []
        self.doc_tokens = []
        self.doc_freqs = {}
        self.doc_len = []
        self.chunks_by_id = {}

        for chunk in chunks:
            tokens = _tokenize(chunk.content)
            self.doc_ids.append(chunk.chunk_id)
            self.doc_tokens.append(tokens)
            self.doc_len.append(len(tokens))
            self.chunks_by_id[chunk.chunk_id] = chunk
            for term in set(tokens):
                self.doc_freqs[term] = self.doc_freqs.get(term, 0) + 1

        self.avg_doc_len = (sum(self.doc_len) / len(self.doc_len)) if self.doc_len else 0.0
        logger.info("bm25_index_built", documents=len(self.doc_ids), avg_len=round(self.avg_doc_len, 1))

    def search(self, query: str, top_k: int = 20) -> List[tuple[str, float]]:
        if not self.doc_ids:
            return []

        n_docs = len(self.doc_ids)
        query_terms = _tokenize(query)
        scores = [0.0] * n_docs

        for term in query_terms:
            df = self.doc_freqs.get(term, 0)
            if df == 0:
                continue
            idf = math.log(1 + (n_docs - df + 0.5) / (df + 0.5))

            for i, tokens in enumerate(self.doc_tokens):
                tf = tokens.count(term)
                if tf == 0:
                    continue
                denom = tf + self.k1 * (1 - self.b + self.b * self.doc_len[i] / max(self.avg_doc_len, 1e-6))
                scores[i] += idf * (tf * (self.k1 + 1)) / max(denom, 1e-6)

        ranked = sorted(
            [(self.doc_ids[i], scores[i]) for i in range(n_docs) if scores[i] > 0],
            key=lambda x: x[1],
            reverse=True,
        )
        return ranked[:top_k]


def reciprocal_rank_fusion(
    ranked_lists: List[List[str]],
    k: int = _RRF_K,
) -> List[tuple[str, float]]:
    """
    Fuses multiple ranked lists of chunk_ids into a single ranking using
    Reciprocal Rank Fusion. Each list contributes 1/(k+rank) per item;
    scores from both lists are summed per chunk_id.
    """
    fused: Dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, chunk_id in enumerate(ranked):
            fused[chunk_id] = fused.get(chunk_id, 0.0) + 1.0 / (k + rank + 1)
    return sorted(fused.items(), key=lambda x: x[1], reverse=True)


class HybridRetriever:
    """
    Orchestrates dense (ChromaDB) + sparse (BM25) retrieval and fuses them
    via RRF. Wraps the existing ChromaKnowledgeStore (or legacy in-memory
    store) rather than replacing it — this is an additive precision layer.
    """

    def __init__(self, dense_store, bm25_index: Optional[BM25Index] = None) -> None:
        self.dense_store = dense_store
        self.bm25_index = bm25_index or BM25Index()

    def refresh_bm25_index(self, all_chunks: List[DocumentChunk]) -> None:
        """Call after ingestion to keep BM25 in sync with the vector store."""
        self.bm25_index.rebuild(all_chunks)

    async def search(
        self,
        query: str,
        domain_filter: Optional[str] = None,
        product_filter: Optional[str] = None,
        top_k: int = 5,
        dense_candidates: int = 20,
        sparse_candidates: int = 20,
    ) -> RetrievalResult:
        # 1. Dense retrieval (over-fetch candidates for better fusion recall)
        dense_result = self.dense_store.search(
            query=query,
            domain_filter=domain_filter,
            product_filter=product_filter,
            top_k=dense_candidates,
        )
        if hasattr(dense_result, "__await__"):
            dense_result = await dense_result

        dense_ranked_ids = [c.chunk_id for c in dense_result.chunks]
        dense_chunks_by_id = {c.chunk_id: c for c in dense_result.chunks}

        # 2. Sparse retrieval (BM25) over the same in-memory index
        sparse_hits = self.bm25_index.search(query, top_k=sparse_candidates)
        sparse_ranked_ids = [chunk_id for chunk_id, _ in sparse_hits]

        # 3. Fuse via Reciprocal Rank Fusion
        fused = reciprocal_rank_fusion([dense_ranked_ids, sparse_ranked_ids])

        # 4. Resolve back to DocumentChunk objects (prefer dense metadata,
        #    fall back to BM25 index's chunk cache for sparse-only hits)
        fused_chunks: List[DocumentChunk] = []
        for chunk_id, fusion_score in fused[: max(top_k * 2, top_k)]:
            chunk = dense_chunks_by_id.get(chunk_id) or self.bm25_index.chunks_by_id.get(chunk_id)
            if chunk is None:
                continue
            # Apply domain/product filters for sparse-only hits that dense
            # search's `where` clause wouldn't have filtered.
            if domain_filter and chunk.domain and chunk.domain.lower() != domain_filter.lower():
                continue
            if product_filter and chunk.product and product_filter.lower() not in chunk.product.lower():
                continue
            chunk.score = round(fusion_score, 4)
            fused_chunks.append(chunk)

        logger.info(
            "hybrid_retrieval_complete",
            query=query[:80],
            dense_hits=len(dense_ranked_ids),
            sparse_hits=len(sparse_ranked_ids),
            fused_hits=len(fused_chunks),
        )

        return RetrievalResult(
            query=query,
            chunks=fused_chunks[:top_k],
            conflict_detected=dense_result.conflict_detected,
            conflict_notes=dense_result.conflict_notes,
            filters_applied={"domain": domain_filter, "product": product_filter, "method": "hybrid_rrf"},
        )


_hybrid_retriever: Optional[HybridRetriever] = None


def get_hybrid_retriever() -> HybridRetriever:
    global _hybrid_retriever
    if _hybrid_retriever is None:
        from app.rag.vector_store import get_knowledge_store
        dense_store = get_knowledge_store()
        _hybrid_retriever = HybridRetriever(dense_store=dense_store)
    return _hybrid_retriever
