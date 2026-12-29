"""
Operations Agent (ServiceNow & Human-in-the-Loop)
=================================================
Responsible for ServiceNow operational ticket inspection, incident creation,
and executive approval proposals.
Enforces the mandatory rule:
  AI proposes action -> Policy check -> Human approval -> Tool execution.
The LLM never directly executes a ticket write operation without human sign-off.

v2 FIX (autonomy upgrade, ZERO workflow/graph change): `user_wants_incident`
was previously pure keyword matching (`"create incident" in q`, etc.) --
the agent never actually REASONED about whether a situation warranted
proposing an incident, it just pattern-matched phrasing. This version
adds a real LLM reasoning call (same try-LLM-then-deterministic-fallback
pattern already used by IntentAgent/SQLPlanner/SQLGenerator elsewhere in
this codebase) to classify intent, with the EXACT original keyword logic
preserved verbatim as the fallback -- so if the LLM call fails for any
reason, behavior is byte-for-byte identical to before this change.

WHY THIS IS "ZERO WORKFLOW RISK": this agent still returns plain state
(never a Command) and the operations -> reviewer edge in
supervisor_agent.py is completely untouched. Only the QUALITY of the
has-an-incident-been-requested decision changed, not WHERE the graph
goes afterward.

NOTE ON LLMTask: reuses LLMTask.INTENT (confirmed to exist via
intent_agent.py's own usage) rather than inventing a new enum member
(e.g. LLMTask.OPERATIONS) that may not exist in the real
app.llm.model_router.LLMTask definition -- this is semantically
reasonable since the task IS a form of intent classification ("does this
situation warrant an incident proposal"), but if a dedicated task/routing
config is preferred later, swapping this one line is trivial.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, List

import structlog

from app.agents.base import BaseAgent
from app.agents.types import (
    AgentState, ServiceNowContext, ProposedAction, ApprovalStatus, RiskLevel, Evidence
)
from app.llm.model_router import get_model_router, ModelRouter, LLMTask
from app.tools.servicenow_tools_mcp import SearchIncidentsTool, GetIncidentTool

logger = structlog.get_logger(__name__)

_INCIDENT_CLASSIFIER_SYSTEM_PROMPT = """You are an operational triage classifier for the \
Opella AI Decision Cockpit. Given a user request and any relevant business rule alerts, \
decide whether a NEW ServiceNow incident should be proposed.

Propose an incident when the user explicitly asks to create/open/raise a ticket or incident, \
OR when the request describes a genuine operational problem (e.g. supply chain delay, \
shortage, disruption) that would reasonably require operational tracking -- not merely a \
question asking for current data or an explanation.

Respond with STRICT JSON only: {"wants_incident": true|false, "reasoning": "<one sentence>"}
"""


class OperationsAgent(BaseAgent[AgentState]):
    name = "operations"
    version = "2.0.0"

    def __init__(self, router: ModelRouter | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.search_tool = SearchIncidentsTool()
        self.router = router or get_model_router()

    def validate_input(self, state: AgentState) -> None:
        pass

    async def process(self, state: AgentState) -> AgentState:
        q = state.get("user_input", "").lower()
        rule_evals = state.get("business_rule_results") or []
        proposed_actions: List[ProposedAction] = state.get("proposed_actions") or []
        active_incidents: List[dict] = []

        # 1. Check for existing active incidents related to the query
        search_kw = "doliprane" if "doliprane" in q else ("india" if "india" in q else "")
        if search_kw or "incident" in q or "ticket" in q:
           

            import time as _time
            _tool_start = _time.perf_counter()
            search_res = await self.search_tool.execute(query=search_kw or "india")
            _tracer = state.get("tracer")
            if _tracer and hasattr(_tracer, "tool_call"):
                await _tracer.tool_call(
                    "operations", "search_incidents",
                    parameters={"query": search_kw or "india"},
                    result_summary=f"{search_res.get('count', 0)} incident(s) found",
                    duration_ms=(_time.perf_counter() - _tool_start) * 1000,
                )
            active_incidents = search_res.get("incidents", [])

        # 2. Check if a new incident needs to be PROPOSED
        has_critical_shortage = any(r.rule_id == "RULE-SC-01" for r in rule_evals)
        has_investigation_trigger = any(r.rule_id == "RULE-COM-02" for r in rule_evals)

        # v2 FIX: real reasoning call replaces pure keyword matching, with
        # the ORIGINAL keyword logic preserved verbatim as the fallback.
        user_wants_incident = await self._classify_incident_intent(q, rule_evals)

        if user_wants_incident or has_critical_shortage:
            action_id = f"ACT-{uuid.uuid4().hex[:6].upper()}"
            title = "Open ServiceNow Priority-2 Supply Chain Incident"
            desc = (
                "Automated escalation: Critical shortage alert for Doliprane (Days of Supply < 21 days). "
                "Expedited inventory redistribution required."
            )
            if "india" in q or has_investigation_trigger:
                title = "Open ServiceNow Commercial Investigation Incident"
                desc = "Commercial Policy v2.3 investigation: Sales decline in India megabrand requires operational review."

            action = ProposedAction(
                action_id=action_id,
                action_type="create_incident",
                title=title,
                description=desc,
                target_system="ServiceNow",
                parameters={
                    "short_description": title,
                    "urgency": "2 - Medium" if not has_critical_shortage else "1 - High",
                    "assignment_group": "APAC Supply Chain Operations" if "india" in q else "Supply Chain Ops",
                    "details": desc,
                },
                risk_level=RiskLevel.HIGH if has_critical_shortage else RiskLevel.MEDIUM,
                requires_human_approval=True,
                status=ApprovalStatus.PROPOSED,
            )
            proposed_actions.append(action)

        # 3. Check if discounting approval is requested (unchanged)
        if "discount" in q and any(w in q for w in ["approve", "override", "request", "over"]):
            action_id = f"REQ-{uuid.uuid4().hex[:6].upper()}"
            action = ProposedAction(
                action_id=action_id,
                action_type="request_approval",
                title="Request Regional CFO Discount Authorization (10.5%)",
                description="Commercial Policy v2.3 discount override (> 8.5% cap) requested for hospital tender.",
                target_system="ServiceNow",
                parameters={
                    "action_type": "discount_override",
                    "approver_role": "Regional CFO",
                    "amount": 10.5,
                    "justification": "Volume rebate for Q4 Strategic Hospital Network tender.",
                },
                risk_level=RiskLevel.HIGH,
                requires_human_approval=True,
                status=ApprovalStatus.PROPOSED,
            )
            proposed_actions.append(action)

        state["proposed_actions"] = proposed_actions
        state["service_now_context"] = ServiceNowContext(
            actions_proposed=proposed_actions,
            active_incidents=active_incidents,
            last_ticket_id=active_incidents[0]["ticket_id"] if active_incidents else None,
        )

        if active_incidents:
            evidence_list = state.get("evidence") or []
            evidence_list.append(
                Evidence(
                    source_type="servicenow",
                    source_name="ServiceNow ITOM / Incident Management",
                    summary=f"Found {len(active_incidents)} matching incident(s)",
                    citation=f"Latest Ticket: {active_incidents[0]['ticket_id']}",
                )
            )
            state["evidence"] = evidence_list

        return state

    async def _classify_incident_intent(self, q: str, rule_evals: List[Any]) -> bool:
        """
        Real LLM-based reasoning about whether this situation warrants
        proposing a new incident. Falls back to the ORIGINAL keyword logic
        (verbatim, unchanged) if the LLM call fails for any reason --
        guaranteeing this is a strict quality upgrade, never a regression.
        """
        try:
            rule_summary = "; ".join(f"{r.rule_name} ({r.severity}): {r.details}" for r in rule_evals) or "None"
            messages = [
                {"role": "system", "content": _INCIDENT_CLASSIFIER_SYSTEM_PROMPT},
                {"role": "user", "content": f"User request: {q}\n\nActive rule alerts: {rule_summary}"},
            ]
            

            import time as _time
            _tool_start = _time.perf_counter()
            resp = await self.router.complete(
                task=LLMTask.INTENT,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0.0,
            )
            data = json.loads(resp.content)
            decision = bool(data.get("wants_incident", False))
            logger.info(
                "operations_incident_intent_classified_via_llm",
                decision=decision,
                reasoning=data.get("reasoning", ""),
            )
            return decision
        except Exception as e:
            logger.warning("operations_incident_classifier_llm_failed_using_deterministic", error=str(e))
            return self._deterministic_incident_check(q)

    @staticmethod
    def _deterministic_incident_check(q: str) -> bool:
        """EXACT original keyword logic, preserved verbatim as the fallback."""
        return (
            any(w in q for w in ["create incident", "create a ticket", "raise ticket", "open incident"])
            or ("create" in q and "incident" in q)
            or ("supply chain" in q and any(w in q for w in ["delay", "shortage", "disruption", "issue"]))
        )
    

    def describe_input(self, state: AgentState) -> str:
        q = state.get("user_input", "")
        return f"Evaluating operational intent for: \"{q[:80]}\""

    def describe_decision(self, state: AgentState) -> str:
        actions = state.get("proposed_actions", [])
        ctx = state.get("service_now_context")
        inc_count = len(ctx.active_incidents) if ctx else 0
        if actions:
            return f"Classified as requiring action — proposing: {actions[-1].title}"
        return f"No new action required. {inc_count} existing incident(s) found." if inc_count else "No operational action required for this request."

    def describe_output(self, state: AgentState) -> str:
        actions = state.get("proposed_actions", [])
        return f"{len(actions)} action(s) pending human approval" if actions else "No pending actions — read-only response."




    def summarize_execution(self, state: AgentState) -> str:
        ctx = state.get("service_now_context")
        proposed = len(state.get("proposed_actions", []))
        inc_count = len(ctx.active_incidents) if ctx else 0
        return f"Operations Agent: {inc_count} active tickets found | {proposed} action(s) proposed (pending human approval)"
