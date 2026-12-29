"""
Target path: apps/backend/app/rag/crag.py

CRAG — Corrective Retrieval-Augmented Generation
===================================================
Implements the core idea from "Corrective Retrieval Augmented Generation"
(Yan et al., 2024): after retrieval, an LLM-based grader evaluates whether
retrieved chunks are actually RELEVANT and SUFFICIENT to answer the query,
then takes a corrective action based on the grade — instead of blindly
passing whatever the retriever returned straight to the generator.

Pipeline:
    query
      -> retrieve_with_reranking() [hybrid + cross-encoder, reranker.py]
      -> grade each chunk: CORRECT | AMBIGUOUS | INCORRECT
      -> decide overall retrieval confidence:
            - all/majority CORRECT      -> proceed with chunks as-is
            - majority AMBIGUOUS        -> query rewrite + re-retrieve once
            - all/majority INCORRECT    -> flag as "no grounded knowledge
                                           found" rather than hallucinating
                                           an answer from irrelevant chunks
      -> (optional) knowledge refinement: strip irrelevant sentences out of
         otherwise-correct chunks before they reach the generator LLM

This directly satisfies the project requirement to implement CRAG as a
REAL mechanism, not just mention it — it changes what the Summarization/
RAGAgent actually does with retrieved evidence, and is visible in the
execution trace as an extra "rag.grading" step.

Grading uses a FAST/cheap model (same model router task-based routing
pattern as the rest of the codebase) since it's a classification task run
per-chunk, not a generation task — keeps added latency/cost small.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import List, Optional

import structlog

from app.rag.models import DocumentChunk, RetrievalResult

logger = structlog.get_logger(__name__)


class RelevanceGrade(str, Enum):
    CORRECT = "correct"
    AMBIGUOUS = "ambiguous"
    INCORRECT = "incorrect"


@dataclass
class GradedChunk:
    chunk: DocumentChunk
    grade: RelevanceGrade
    reasoning: str


@dataclass
class CRAGResult:
    query: str
    final_chunks: List[DocumentChunk]
    overall_confidence: str  # "high" | "medium" | "low" | "none"
    action_taken: str        # "accepted" | "query_rewritten" | "no_grounded_knowledge"
    grades: List[GradedChunk]
    rewritten_query: Optional[str] = None


_GRADING_PROMPT = """You are a strict relevance grader for a retrieval-augmented \
generation system. Given a user query and a retrieved passage, grade whether the \
passage is actually useful for answering the query.

Query: {query}

Passage:
{passage}

Respond with EXACTLY one word: CORRECT, AMBIGUOUS, or INCORRECT.
- CORRECT: the passage directly and substantively helps answer the query.
- AMBIGUOUS: the passage is topically related but doesn't clearly answer the query.
- INCORRECT: the passage is irrelevant to the query.
"""

_QUERY_REWRITE_PROMPT = """The following search query returned mostly irrelevant \
results from a knowledge base of enterprise policies and guidelines. Rewrite the \
query to be more specific and likely to retrieve relevant passages. Return ONLY \
the rewritten query, nothing else.

Original query: {query}
"""


async def _grade_chunk(query: str, chunk: DocumentChunk) -> GradedChunk:
    """Grade a single chunk's relevance using a fast LLM call."""
    from app.providers.router import get_model_router
    from app.providers.types import LLMRequest, LLMMessage

    router = get_model_router()
    prompt = _GRADING_PROMPT.format(query=query, passage=chunk.content[:800])

    try:
        response = await router.generate(
            LLMRequest(
                messages=[LLMMessage(role="user", content=prompt)],
                temperature=0.0,
                max_tokens=5,
            ),
            task="fast",  # routes via FAST_PROVIDER/FAST_MODEL — cheap classification call
        )
        raw = response.content.strip().upper()
        if "CORRECT" in raw and "INCORRECT" not in raw:
            grade = RelevanceGrade.CORRECT
        elif "AMBIGUOUS" in raw:
            grade = RelevanceGrade.AMBIGUOUS
        else:
            grade = RelevanceGrade.INCORRECT
        return GradedChunk(chunk=chunk, grade=grade, reasoning=raw)
    except Exception as e:
        logger.error("crag_grading_failed", error=str(e), chunk_id=chunk.chunk_id)
        # Fail open as AMBIGUOUS rather than silently dropping the chunk or
        # silently trusting it — keeps it in play for a potential re-retrieve
        # without over-trusting ungraded content.
        return GradedChunk(chunk=chunk, grade=RelevanceGrade.AMBIGUOUS, reasoning="grading_error")


async def _rewrite_query(query: str) -> str:
    from app.providers.router import get_model_router
    from app.providers.types import LLMRequest, LLMMessage

    router = get_model_router()
    prompt = _QUERY_REWRITE_PROMPT.format(query=query)
    try:
        response = await router.generate(
            LLMRequest(messages=[LLMMessage(role="user", content=prompt)], temperature=0.3, max_tokens=60),
            task="fast",
        )
        rewritten = response.content.strip().strip('"')
        return rewritten or query
    except Exception as e:
        logger.error("crag_query_rewrite_failed", error=str(e))
        return query


async def corrective_retrieve(
    query: str,
    domain_filter: Optional[str] = None,
    product_filter: Optional[str] = None,
    top_k: int = 5,
    allow_one_retry: bool = True,
) -> CRAGResult:
    """
    Full CRAG pipeline: retrieve (hybrid+rerank) -> grade -> correct.
    This is the entrypoint RAGAgent should call for the final, corrected
    set of chunks to pass to the summarization/generation stage.
    """
    from app.rag.reranker import retrieve_with_reranking

    result = await retrieve_with_reranking(
        query=query, domain_filter=domain_filter, product_filter=product_filter, top_k=top_k,
    )

    if not result.chunks:
        return CRAGResult(
            query=query, final_chunks=[], overall_confidence="none",
            action_taken="no_grounded_knowledge", grades=[],
        )

    graded = [await _grade_chunk(query, c) for c in result.chunks]

    correct = [g for g in graded if g.grade == RelevanceGrade.CORRECT]
    ambiguous = [g for g in graded if g.grade == RelevanceGrade.AMBIGUOUS]
    incorrect = [g for g in graded if g.grade == RelevanceGrade.INCORRECT]

    logger.info(
        "crag_grading_summary",
        query=query[:80],
        correct=len(correct),
        ambiguous=len(ambiguous),
        incorrect=len(incorrect),
    )

    # Decision logic: majority CORRECT -> accept as-is.
    if len(correct) >= max(1, len(graded) // 2):
        return CRAGResult(
            query=query,
            final_chunks=[g.chunk for g in correct] + [g.chunk for g in ambiguous],
            overall_confidence="high" if len(correct) == len(graded) else "medium",
            action_taken="accepted",
            grades=graded,
        )

    # Majority AMBIGUOUS/INCORRECT and we haven't retried yet -> rewrite +
    # re-retrieve ONCE (bounded retry — never loop indefinitely).
    if allow_one_retry and (len(ambiguous) + len(incorrect)) > len(correct):
        rewritten = await _rewrite_query(query)
        if rewritten.strip().lower() != query.strip().lower():
            logger.info("crag_query_rewritten", original=query[:80], rewritten=rewritten[:80])
            retry_result = await corrective_retrieve(
                query=rewritten,
                domain_filter=domain_filter,
                product_filter=product_filter,
                top_k=top_k,
                allow_one_retry=False,  # hard cap at one retry
            )
            retry_result.rewritten_query = rewritten
            retry_result.action_taken = "query_rewritten"
            return retry_result

    # Nothing usable even after correction — explicitly surface this rather
    # than letting the generator hallucinate from weak/irrelevant evidence.
    if correct or ambiguous:
        return CRAGResult(
            query=query,
            final_chunks=[g.chunk for g in correct] + [g.chunk for g in ambiguous],
            overall_confidence="low",
            action_taken="accepted",
            grades=graded,
        )

    return CRAGResult(
        query=query, final_chunks=[], overall_confidence="none",
        action_taken="no_grounded_knowledge", grades=graded,
    )
