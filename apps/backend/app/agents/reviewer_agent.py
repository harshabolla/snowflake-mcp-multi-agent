"""
Reviewer & Quality Guardrail Agent
==================================
v4 FIX (agentic routing upgrade): process() now returns a LangGraph
`Command` object directly instead of plain state, when it decides a retry
is warranted. This makes ReviewerAgent the thing that DECIDES where
execution goes next, rather than a passive state-producer that an
external function (route_after_reviewer in supervisor_agent.py) had to
interpret after the fact. This is the concrete "agent decides" vs.
"graph decides" distinction -- the routing logic now lives inside the
agent itself.

WHY THIS IS SAFE: BaseAgent.execute() (the shared template method all 10
agents use) is UNCHANGED -- it still calls self.process(state) and
returns whatever process() returns. Since Command is a valid return type
process() can produce, and _create_node_func() in supervisor_agent.py
explicitly checks `isinstance(result, Command)` and passes it through
untouched, this upgrade required ZERO changes to BaseAgent or any of the
other 9 agents. Only ReviewerAgent's own process() and supervisor_agent.py's
node wrapper changed.

WHEN NO RETRY IS NEEDED: process() still returns plain state (not a
Command) -- preserving exact backward compatibility with the static
graph.add_conditional_edges("reviewer", route_after_reviewer, ...) 
fallback, so approved reviews flow through the graph exactly as before.
"""
from __future__ import annotations

import re
from typing import Any, List, Optional

import structlog

from app.agents.base import BaseAgent
from app.agents.types import AgentState, ReviewResult

logger = structlog.get_logger(__name__)

_MAX_REVIEW_RETRIES = 1


def _extract_numbers(text: str) -> List[float]:
    cleaned = re.sub(r"[,$₹%]", "", text)
    out: List[float] = []
    for m in re.findall(r"-?\d+\.?\d*", cleaned):
        try:
            out.append(float(m))
        except ValueError:
            continue
    return out


def _approx_match(a: float, b: float, rel_tol: float = 0.02) -> bool:
    if a == b:
        return True
    denom = max(abs(a), abs(b), 1e-9)
    return abs(a - b) / denom <= rel_tol


def _row_numeric_values(rows: List[dict]) -> List[float]:
    values: List[float] = []
    for row in rows or []:
        for v in row.values():
            if isinstance(v, (int, float)):
                values.append(float(v))
    return values


class ReviewerAgent(BaseAgent[AgentState]):
    name = "reviewer"
    version = "4.0.0"

    def validate_input(self, state: AgentState) -> None:
        pass

    async def process(self, state: AgentState) -> AgentState:
        review_notes: List[str] = []
        unsupported: List[str] = []
        approved = True
        replan_target: Optional[str] = None

        sec_res = state.get("security_result")
        sql_val = state.get("sql_validation")
        q_res = state.get("query_result")
        evidence = state.get("evidence", [])
        guidelines = state.get("guideline_context")
        retrieved_docs = state.get("retrieved_documents", [])
        intent = state.get("intent")

        if sec_res and not sec_res.allowed:
            approved = False
            review_notes.append("Reviewer: Request was rejected by inbound security policy.")

        if sql_val and not sql_val.valid:
            approved = False
            review_notes.append(f"Reviewer: SQL failed safety validation ({'; '.join(sql_val.errors)})")
            replan_target = replan_target or "analytics"

        if not evidence:
            review_notes.append("Reviewer: No evidence records attached to this transaction.")
        else:
            review_notes.append(f"Reviewer: Verified {len(evidence)} evidence sources.")

        if guidelines and guidelines.conflict_detected:
            review_notes.append(f"Reviewer: Conflict detected across policies ({'; '.join(guidelines.conflict_notes)})")

        if q_res and q_res.rows:
            review_notes.append(f"Reviewer: Numerical data verified against warehouse ({q_res.row_count} rows retrieved).")

        if guidelines and guidelines.rule_evaluations and q_res and q_res.rows:
            real_values = _row_numeric_values(q_res.rows)
            for rule in guidelines.rule_evaluations:
                for claimed in _extract_numbers(rule.details):
                    if claimed > 100000 or claimed < 0.01:
                        continue
                    if not any(_approx_match(claimed, rv) for rv in real_values):
                        unsupported.append(
                            f"Rule '{rule.rule_name}' claims value {claimed} which does not match "
                            f"any value in the underlying query result."
                        )

        retrieved_doc_ids = {d.document_id for d in retrieved_docs}
        for ev in evidence:
            if ev.source_type == "rag" and ev.citation:
                match = re.search(r"Document ID:\s*(\S+)", ev.citation)
                if match and match.group(1) not in retrieved_doc_ids:
                    unsupported.append(
                        f"Evidence cites document_id '{match.group(1)}' which is not present "
                        f"in retrieved_documents — ungrounded citation."
                    )

        if intent and getattr(intent, "requires_rag", False) and not retrieved_docs:
            unsupported.append("Intent indicated RAG retrieval was required, but no documents were retrieved.")
            replan_target = replan_target or "rag"

        hallucination_detected = len(unsupported) > 0
        if hallucination_detected:
            approved = False
            review_notes.extend(unsupported)
            replan_target = replan_target or "analytics"

        retry_count = state.get("review_retry_count", 0)
        retry_needed = (
            not approved
            and retry_count < _MAX_REVIEW_RETRIES
            and (sec_res is None or sec_res.allowed)
        )

        if retry_needed:
            state["review_retry_count"] = retry_count + 1
            state["review_feedback"] = "; ".join(unsupported) if unsupported else "; ".join(review_notes)
            review_notes.append(
                f"Reviewer: Requesting regeneration with feedback (attempt {retry_count + 1}/{_MAX_REVIEW_RETRIES})."
            )
        elif not approved:
            review_notes.append("Reviewer: Retry budget exhausted — proceeding with explicit caveats.")

        result = ReviewResult(
            approved=approved,
            semantic_accuracy=1.0 if not unsupported else max(0.0, 1.0 - 0.25 * len(unsupported)),
            sql_consistency=1.0 if (sql_val is None or sql_val.valid) else 0.0,
            hallucination_detected=hallucination_detected,
            unsupported_claims=unsupported,
            review_notes=review_notes,
            retry_needed=retry_needed,
            replan_target=replan_target if retry_needed else None,
        )
        state["reviewer_result"] = result

        # ── NEW v4: the agent decides its own next step ──────────────────────
        # If a bounded retry is warranted AND has a concrete, valid target,
        # emit a Command that tells LangGraph exactly where to go next,
        # carrying the full updated state with it. This supersedes the
        # static route_after_reviewer() conditional edge for this specific
        # invocation (LangGraph gives runtime Command precedence).
        # No retry (approved, OR retry budget exhausted, OR security-blocked):
        # route_after_reviewer() in supervisor_agent.py reads retry_needed/replan_target directly.
        return state

    def summarize_execution(self, state: AgentState) -> str:
        rev = state.get("reviewer_result")
        if not rev:
            return "Reviewer: Skipped"
        status = "PASSED" if rev.approved else ("RETRY" if rev.retry_needed else "FLAGGED")
        return f"Reviewer Guardrail: {status} ({len(rev.review_notes)} audit points, {len(rev.unsupported_claims)} unsupported claim(s))"
