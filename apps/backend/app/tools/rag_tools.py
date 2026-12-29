"""
Target path: apps/backend/app/tools/rag_tools.py   (REPLACE)

RAG Knowledge Tools — now using the ADVANCED retrieval pipeline
===================================================================
BEFORE: called `self.store.search(...)` directly — Level 1 "Naive RAG"
(single dense-vector pass, hashed/TF-IDF embeddings, no reranking, no
self-correction). This was the actual gap: hybrid_retriever.py,
reranker.py, and crag.py were all built and tested in isolation earlier,
but this tool — the ONLY thing your agents actually call for RAG — never
invoked any of them.

AFTER: calls `corrective_retrieve()` from app.rag.crag, which runs the
full Level 2 "Advanced RAG" pipeline:
    query
      -> hybrid retrieval (dense + BM25, fused via Reciprocal Rank Fusion)
      -> cross-encoder reranking (precision pass over top candidates)
      -> CRAG grading (LLM-graded CORRECT/AMBIGUOUS/INCORRECT per chunk)
      -> bounded one-shot query rewrite + re-retrieve if initial results
         are weak
      -> explicit "no_grounded_knowledge" signal if nothing usable is
         found, rather than silently returning weak/irrelevant chunks

Return shape is backward-compatible with the old tool (status, count,
chunks, conflict_detected, conflict_notes) with THREE new fields added
(action_taken, confidence, rewritten_query) so callers/UI can surface
retrieval quality transparently — matching the "explainability, not
hidden chain-of-thought" principle from your architecture doc.

Falls back to the legacy EnterpriseKnowledgeStore.search() path ONLY if
the advanced pipeline's dependencies (sentence-transformers) are not
installed — logs a clear warning when this happens so degraded mode is
never silent.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

import structlog

from app.tools.base import BaseTool

logger = structlog.get_logger(__name__)


def _chunk_to_dict(chunk: Any) -> Dict[str, Any]:
    """Handles both Pydantic BaseModel chunks (.model_dump()) and plain
    dataclass chunks (vars()), so this tool works regardless of which
    DocumentChunk implementation is active in app.rag.models."""
    if hasattr(chunk, "model_dump"):
        return chunk.model_dump()
    if hasattr(chunk, "__dict__"):
        return {k: v for k, v in vars(chunk).items() if not k.startswith("_")}
    return dict(chunk)


class SearchKnowledgeBaseTool(BaseTool):
    name = "rag_search_knowledge_base"
    description = "Retrieve relevant policy sections, supply chain guidelines, and SOPs using hybrid search, reranking, and self-correction (CRAG)."
    target_system = "Enterprise Knowledge Store"
    risk_level = "low"
    requires_approval = False
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Natural language query to search documents for.",
            },
            "domain": {
                "type": "string",
                "enum": ["commercial", "supply_chain", "finance", "governance"],
                "description": "Optional domain filter.",
            },
            "product": {
                "type": "string",
                "description": "Optional product filter (e.g. Doliprane, Allegra).",
            },
            "top_k": {
                "type": "integer",
                "default": 3,
                "description": "Number of relevant chunks to retrieve.",
            },
        },
        "required": ["query"],
    }

    def __init__(self) -> None:
        super().__init__()

    async def execute(self, **kwargs: Any) -> Dict[str, Any]:
        query = kwargs.get("query", "")
        domain = kwargs.get("domain")
        product = kwargs.get("product")
        top_k = kwargs.get("top_k", 3)

        try:
            return await self._execute_advanced(query, domain, product, top_k)
        except ImportError as e:
            logger.warning(
                "rag_advanced_pipeline_unavailable_falling_back",
                reason=str(e),
                hint="pip install sentence-transformers to enable hybrid search + reranking + CRAG",
            )
            return await self._execute_legacy_fallback(query, domain, product, top_k)

    async def _execute_advanced(
        self, query: str, domain: Optional[str], product: Optional[str], top_k: int
    ) -> Dict[str, Any]:
        from app.rag.crag import corrective_retrieve

        result = await corrective_retrieve(
            query=query,
            domain_filter=domain,
            product_filter=product,
            top_k=top_k,
        )

        if result.action_taken == "no_grounded_knowledge":
            logger.info("rag_no_grounded_knowledge_found", query=query[:80])
            return {
                "status": "no_results",
                "count": 0,
                "chunks": [],
                "conflict_detected": False,
                "conflict_notes": [],
                "confidence": "none",
                "action_taken": result.action_taken,
                "message": "No sufficiently relevant knowledge found after hybrid retrieval, "
                           "reranking, and corrective re-retrieval.",
            }

        chunks_as_dicts = [_chunk_to_dict(c) for c in result.final_chunks]

        # Conflict detection: multiple distinct document versions in the final set
        versions = {c.get("document_name"): c.get("version") for c in chunks_as_dicts}
        conflict_detected = len(versions) > 1 and len(set(versions.values())) > 1
        conflict_notes = (
            ["Multiple policy versions retrieved across documents."] if conflict_detected else []
        )

        logger.info(
            "rag_advanced_retrieval_complete",
            query=query[:80],
            action_taken=result.action_taken,
            confidence=result.overall_confidence,
            chunks_returned=len(chunks_as_dicts),
            rewritten_query=result.rewritten_query,
        )

        return {
            "status": "success",
            "count": len(chunks_as_dicts),
            "chunks": chunks_as_dicts,
            "conflict_detected": conflict_detected,
            "conflict_notes": conflict_notes,
            "confidence": result.overall_confidence,
            "action_taken": result.action_taken,
            "rewritten_query": result.rewritten_query,
        }

    async def _execute_legacy_fallback(
        self, query: str, domain: Optional[str], product: Optional[str], top_k: int
    ) -> Dict[str, Any]:
        """Degraded-mode fallback — only used if sentence-transformers isn't
        installed. Explicitly marked as degraded in the response so this
        never silently masquerades as the full pipeline."""
        from app.rag.vector_store import get_knowledge_store

        store = get_knowledge_store()
        result = store.search(query=query, domain_filter=domain, product_filter=product, top_k=top_k)
        if hasattr(result, "__await__"):
            result = await result

        return {
            "status": "success",
            "count": len(result.chunks),
            "chunks": [_chunk_to_dict(c) for c in result.chunks],
            "conflict_detected": result.conflict_detected,
            "conflict_notes": result.conflict_notes,
            "confidence": "unknown",
            "action_taken": "legacy_fallback",
            "degraded_mode": True,
            "degraded_reason": "Advanced RAG pipeline (hybrid search + reranking + CRAG) unavailable — "
                                "install sentence-transformers to enable it.",
        }
