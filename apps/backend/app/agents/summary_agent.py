"""
Summary & Synthesis Agent
=========================
Synthesizes verified data, policy guidelines, operational context, and evidence
into an authoritative, explainable executive answer.
Never exposes hidden chain-of-thought; exposes explicit business evidence.

v2 FIX #1 (critical): `_deterministic_synthesis` previously contained
HARDCODED fabricated narrative text ("India commercial net sales declined
due to a 14.2% drop in Doliprane volume...", "18.5 Days of Supply", etc.)
that fired whenever the LLM call failed — presenting fake specific numbers
as real findings. Replaced with synthesis built ONLY from actual
state data (query_result.rows / business_rule_results / retrieved_documents).
Explicitly says "unable to synthesize" if none of those have real content.

v2 FIX #2: process() never read state.get("reviewer_result") at all — even
when ReviewerAgent flagged hallucination_detected=True, that verdict never
reached the user. Now appends an explicit caveat and downgrades confidence
when the Reviewer did not approve.
"""
from __future__ import annotations

import json
from typing import Any

import structlog

from app.agents.base import BaseAgent
from app.agents.types import AgentState, FinalResponse
from app.llm.model_router import get_model_router, ModelRouter, LLMTask

logger = structlog.get_logger(__name__)


class SummaryAgent(BaseAgent[AgentState]):
    name = "summary"
    version = "2.0.0"

    def __init__(self, router: ModelRouter | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.router = router or get_model_router()

    def validate_input(self, state: AgentState) -> None:
        pass

    async def process(self, state: AgentState) -> AgentState:
        sec = state.get("security_result")
        if sec and not sec.allowed:
            blocked_reason = sec.injection.reason or (sec.policy_notes[0] if sec.policy_notes else "Security policy violation")
            state["final_response"] = FinalResponse(
                answer=f"🔒 Request blocked by Opella Security Gateway: {blocked_reason}.",
                summary_bullets=["Security policy violation detected", "Transaction aborted"],
                confidence=1.0,
                confidence_label="high",
            )
            return state

        user_q = state.get("user_input", "")
        q_res = state.get("query_result")
        docs = state.get("retrieved_documents", [])
        rules = state.get("business_rule_results", [])
        actions = state.get("proposed_actions", [])

        try:
            data_context = ""
            if q_res and q_res.rows:
                data_context += f"\nWarehouse Data ({q_res.row_count} rows):\n" + json.dumps(q_res.rows[:10], indent=2)
            if docs:
                data_context += "\nRetrieved Guidelines:\n" + "\n".join(
                    f"- {d.document_name} ({d.section}): {d.content[:200]}" for d in docs
                )
            if rules:
                data_context += "\nBusiness Rules Evaluated:\n" + "\n".join(
                    f"- {r.rule_name} ({r.severity}): {r.details}" for r in rules
                )
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are the Opella AI Decision Cockpit assistant for executive healthcare analytics. "
                        "Synthesize a factual, professional business answer in 2-3 clear sentences based ONLY on provided data. "
                        "Cite relevant guidelines or warehouse metrics directly. Never state a number not present in the data."
                    ),
                },
                {
                    "role": "user",
                    "content": f"User Question: {user_q}\n\nContext:\n{data_context}",
                },
            ]
            resp = await self.router.complete(
                task=LLMTask.SUMMARY,
                messages=messages,
                temperature=0.2,
                max_tokens=400,
            )
            answer_text = resp.content
        except Exception as e:
            logger.warning("summary_llm_failed_using_deterministic_synthesis", error=str(e))
            answer_text = self._deterministic_synthesis(state)

        # ── NEW: surface the Reviewer's verdict instead of silently ignoring it ──
        reviewer_result = state.get("reviewer_result")
        review_caveat = ""
        confidence = 0.92
        confidence_label = "high"

        if reviewer_result and not reviewer_result.approved:
            issues = reviewer_result.unsupported_claims or reviewer_result.review_notes
            review_caveat = (
                "\n\n⚠️ **Note**: This response did not pass all automated verification checks: "
                + "; ".join(issues) + "."
            )
            confidence = 0.55
            confidence_label = "low"

        if actions:
            answer_text += f"\n\n📋 **Action Required**: {actions[0].title}. Please review the proposed action card below."

        if review_caveat:
            answer_text += review_caveat

        state["final_response"] = FinalResponse(
            answer=answer_text,
            summary_bullets=[f"{len(state.get('evidence', []))} evidence sources verified"],
            confidence=confidence,
            confidence_label=confidence_label,
            adapter_disclaimer=q_res.adapter if q_res else None,
        )
        return state

    def _deterministic_synthesis(self, state: AgentState) -> str:
        """
        v2: builds the summary ONLY from state's actual data — never prints
        a number, percentage, or specific claim that isn't directly derived
        from query_result.rows / business_rule_results / retrieved_documents.
        If none of those have real content, explicitly says so rather than
        inventing a plausible-sounding answer.
        """
        q_res = state.get("query_result")
        rules = state.get("business_rule_results", [])
        docs = state.get("retrieved_documents", [])

        parts: list[str] = []

        if q_res and q_res.rows:
            sample = q_res.rows[:3]
            row_descriptions = [", ".join(f"{k}={v}" for k, v in row.items()) for row in sample]
            parts.append(
                f"Queried the analytical warehouse and found {q_res.row_count} matching record(s). "
                f"Sample: {'; '.join(row_descriptions)}."
            )
        elif q_res and q_res.error:
            parts.append(f"The analytical query could not be completed: {q_res.error}")

        if rules:
            violations = [r for r in rules if not r.passed]
            if violations:
                parts.append(
                    "Relevant policy alerts: "
                    + "; ".join(f"{r.rule_name} ({r.severity}): {r.details}" for r in violations)
                )

        if docs:
            parts.append(
                f"Retrieved {len(docs)} governed policy document(s), most relevant: "
                f"{docs[0].document_name} ({docs[0].section})."
            )

        if not parts:
            return (
                "I was unable to synthesize a response from an LLM call, and no query results, "
                "guideline evaluations, or retrieved documents were available to construct a "
                "fallback summary from real data. Please rephrase your question or try again."
            )

        return " ".join(parts)

    def summarize_execution(self, state: AgentState) -> str:
        return "Summary Agent: Final executive response synthesized."
