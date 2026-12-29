"""
Target path: apps/backend/app/rag/chroma_store.py

Chroma-backed Enterprise Knowledge Store — Real Embeddings + Persistence
==========================================================================
Drop-in alternative to the in-memory TF-IDF EnterpriseKnowledgeStore in
vector_store.py. Implements the SAME public interface (`search()` returns
a RetrievalResult of DocumentChunk objects), so RAGAgent and rag_tools.py
require ZERO changes — this honors the existing dependency-inversion
pattern (agents depend on `get_knowledge_store()`, not a concrete class).

Persists embeddings to disk (CHROMA_PERSIST_DIR) so re-starting the
backend does NOT require re-embedding documents (cost + latency win).
Re-ingestion is handled separately by rag/ingestion.py (idempotent upsert).
"""
from __future__ import annotations

from typing import List, Optional

import structlog

from app.rag.models import DocumentChunk, RetrievalResult

logger = structlog.get_logger(__name__)


class ChromaKnowledgeStore:
    """Real persistent vector store using ChromaDB + configured embedding provider."""

    def __init__(self, persist_dir: str, collection_name: str) -> None:
        self.persist_dir = persist_dir
        self.collection_name = collection_name
        self._client = None
        self._collection = None
        self._indexed = False

    def initialize(self) -> None:
        if self._indexed:
            return
        try:
            import chromadb
            self._client = chromadb.PersistentClient(path=self.persist_dir)
            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            count = self._collection.count()
            logger.info(
                "chroma_store_initialized",
                collection=self.collection_name,
                persist_dir=self.persist_dir,
                existing_chunks=count,
            )
            if count == 0:
                logger.warning(
                    "chroma_collection_empty",
                    hint="Run `python -m app.rag.ingestion` to populate the knowledge base.",
                )
        except ImportError:
            raise RuntimeError(
                "chromadb not installed. Run: pip install chromadb"
            )
        self._indexed = True

    async def search(
        self,
        query: str,
        domain_filter: Optional[str] = None,
        product_filter: Optional[str] = None,
        top_k: int = 5,
        min_score: float = 0.15,
    ) -> RetrievalResult:
        if not self._indexed:
            self.initialize()

        from app.rag.embeddings import get_embedding_provider

        provider = get_embedding_provider()
        query_vec = await provider.embed_query(query)

        where: dict = {}
        if domain_filter:
            where["domain"] = domain_filter.lower()
        if product_filter:
            # Chroma `where` only supports exact match; product filter applied
            # again post-hoc below since products are stored as comma-joined strings.
            pass

        raw = self._collection.query(
            query_embeddings=[query_vec],
            n_results=max(top_k * 3, top_k),  # over-fetch, then post-filter
            where=where or None,
        )

        chunks: List[DocumentChunk] = []
        ids = raw.get("ids", [[]])[0]
        docs = raw.get("documents", [[]])[0]
        metas = raw.get("metadatas", [[]])[0]
        dists = raw.get("distances", [[]])[0]

        for cid, content, meta, dist in zip(ids, docs, metas, dists):
            # Chroma cosine distance -> similarity score
            score = max(0.0, 1.0 - dist)
            if score < min_score:
                continue
            product_tag = meta.get("product") or None
            if product_filter and product_tag and product_filter.lower() not in product_tag.lower():
                continue
            chunk = DocumentChunk(
                chunk_id=cid,
                document_id=meta.get("document_id", cid),
                document_name=meta.get("document_name", "Unknown Document"),
                version=meta.get("version", "1.0"),
                domain=meta.get("domain", "general"),
                product=product_tag,
                section=meta.get("section", ""),
                content=content,
                status=meta.get("status", "active"),
                is_active=meta.get("status", "active") == "active",
                keywords=[],
            )
            chunk.score = round(score, 3)
            chunks.append(chunk)

        chunks.sort(key=lambda c: c.score, reverse=True)
        top_results = chunks[:top_k]

        conflict_detected = False
        conflict_notes: List[str] = []
        versions = {c.document_name: c.version for c in top_results}
        if len(versions) > 1 and len(set(versions.values())) > 1:
            conflict_detected = True
            conflict_notes.append("Multiple policy versions retrieved across documents.")

        return RetrievalResult(
            query=query,
            chunks=top_results,
            conflict_detected=conflict_detected,
            conflict_notes=conflict_notes,
            filters_applied={"domain": domain_filter, "product": product_filter},
        )

    def get_status(self) -> dict:
        if not self._indexed:
            return {"status": "not_initialized"}
        return {
            "status": "ready",
            "collection": self.collection_name,
            "chunk_count": self._collection.count(),
            "persist_dir": self.persist_dir,
        }


_chroma_store: Optional[ChromaKnowledgeStore] = None


def get_chroma_store() -> ChromaKnowledgeStore:
    global _chroma_store
    if _chroma_store is None:
        from app.core.config import settings
        _chroma_store = ChromaKnowledgeStore(
            persist_dir=settings.CHROMA_PERSIST_DIR,
            collection_name=settings.CHROMA_COLLECTION_NAME,
        )
        _chroma_store.initialize()
    return _chroma_store
