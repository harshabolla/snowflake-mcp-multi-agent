"""
RAG Knowledge Agent
===================
Responsible exclusively for retrieving governed enterprise policies, SOPs,
and guidelines. Populates retrieved_documents and evidence in state.

v2 FIX: previously called `self.store.search(...)` directly against
EnterpriseKnowledgeStore — Level-1 naive RAG (single dense-vector pass,
no reranking, no self-correction), bypassing the hybrid search + 
cross-encoder reranker + CRAG pipeline entirely, even though that pipeline
was built and tested. Now calls SearchKnowledgeBaseTool.execute(), which
internally runs hybrid retrieval (dense+BM25 RRF) -> cross-encoder rerank
-> CRAG grading -> bounded query-rewrite retry -> explicit "no_results"
signal if nothing grounded is found. This also correctly follows the
"agents call tools, never touch external systems/stores directly"
architecture principle — RAGAgent now depends on a Tool, same pattern as
AnalyticsAgent depending on WarehouseClient via a tool-like interface.
"""
from __future__ import annotations

from typing import Any

import structlog

from app.agents.base import BaseAgent
from app.agents.types import (
    AgentState, RetrievedDocument, Evidence
)

logger = structlog.get_logger(__name__)


class RAGAgent(BaseAgent[AgentState]):
    name = "rag"
    version = "2.0.0"

    def __init__(self, search_tool: Any = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        if search_tool is not None:
            self.search_tool = search_tool
        else:
            from app.tools.rag_tools import SearchKnowledgeBaseTool
            self.search_tool = SearchKnowledgeBaseTool()

    def validate_input(self, state: AgentState) -> None:
        if "user_input" not in state and "normalized_input" not in state:
            raise ValueError("RAGAgent requires 'user_input' or 'normalized_input'.")

    async def process(self, state: AgentState) -> AgentState:
        query = state.get("normalized_input") or state.get("user_input", "")
        intent = state.get("intent")
        domain = None
        product = None
        if intent:
            if "supply" in query.lower() or "inventory" in query.lower() or "dos" in query.lower():
                domain = "supply_chain"
            elif "discount" in query.lower() or "pricing" in query.lower() or "margin" in query.lower():
                domain = "commercial"
            if intent.entities:
                for ent in intent.entities:
                    if ent.entity_type == "product":
                        product = ent.name
                        break

        
        import time as _time
        _tool_start = _time.perf_counter()
        result = await self.search_tool.execute(query=query, domain=domain, product=product, top_k=3)
        _tracer = state.get("tracer")
        if _tracer and hasattr(_tracer, "tool_call"):
            await _tracer.tool_call(
                "rag", "rag_search_knowledge_base",
                parameters={"query": query[:100], "domain": domain, "product": product},
                result_summary=f"{result.get('count', 0)} chunk(s), confidence={result.get('confidence', 'unknown')}, action={result.get('action_taken', 'n/a')}",
                duration_ms=(_time.perf_counter() - _tool_start) * 1000,
            )
        
        retrieved: list[RetrievedDocument] = []
        evidence_list = state.get("evidence") or []

        for c in result.get("chunks", []):
            doc = RetrievedDocument(
                document_id=c.get("document_id", ""),
                document_name=c.get("document_name", ""),
                version=c.get("version", "1.0"),
                domain=c.get("domain", "general"),
                product=c.get("product"),
                section=c.get("section"),
                content=c.get("content", ""),
                score=c.get("rerank_score") or c.get("score", 1.0),
                is_active=c.get("is_active", True),
            )
            retrieved.append(doc)
            evidence_list.append(
                Evidence(
                    source_type="rag",
                    source_name=f"{doc.document_name} ({doc.version})",
                    summary=f"Section: {doc.section}",
                    citation=f"Document ID: {doc.document_id} [score={doc.score}]",
                )
            )

        state["retrieved_documents"] = retrieved
        state["evidence"] = evidence_list

        if result.get("conflict_detected"):
            state["warnings"] = state.get("warnings", []) + [
                f"Policy Conflict: {'; '.join(result.get('conflict_notes', []))}"
            ]

        if result.get("status") == "no_results":
            state["warnings"] = state.get("warnings", []) + [
                result.get("message", "No sufficiently relevant knowledge found.")
            ]

        return state

    def describe_input(self, state: AgentState) -> str:
        query = state.get("normalized_input") or state.get("user_input", "")
        return f"Searching knowledge base for: \"{query[:80]}\""

    def describe_decision(self, state: AgentState) -> str:
        docs = state.get("retrieved_documents", [])
        if not docs:
            return "No sufficiently relevant documents found after hybrid retrieval + CRAG correction."
        domains = {d.domain for d in docs}
        return f"Retrieved {len(docs)} chunk(s) across domain(s): {', '.join(domains)}, top score {docs[0].score:.2f}"

    def describe_output(self, state: AgentState) -> str:
        docs = state.get("retrieved_documents", [])
        if not docs:
            return "No knowledge grounding available for this query."
        return f"Evidence attached: {docs[0].document_name} ({docs[0].version}) and {len(docs)-1} other source(s)" if len(docs) > 1 else f"Evidence attached: {docs[0].document_name} ({docs[0].version})"

    def summarize_execution(self, state: AgentState) -> str:
        docs = state.get("retrieved_documents", [])
        return f"RAG Agent: Retrieved {len(docs)} policy sections (advanced hybrid+rerank+CRAG pipeline)."
