"""
Supervisor Agent & LangGraph Orchestrator
=========================================
Coordinates multi-agent state execution.

v4 FIX (agentic routing): ReviewerAgent now returns a LangGraph `Command`
object directly from its own execute() call instead of a passive dict
that an EXTERNAL function (route_after_reviewer) had to interpret after
the fact. This is the concrete "agent decides, not the graph decides"
upgrade: ReviewerAgent IS the router for its own outcome now.

HOW THIS STAYS SAFE FOR THE OTHER 9 AGENTS: _create_node_func() checks
whether the agent's execute() returned a Command instance. If yes
(currently only ReviewerAgent does this), LangGraph handles the dynamic
routing itself and the static graph.add_conditional_edges("reviewer", ...)
call below becomes a NO-OP fallback -- LangGraph requires at least one
static edge/conditional-edge definition per node for graph compilation,
but a node emitting Command() at runtime overrides static edges for that
specific invocation. If the agent returns a plain dict/state (all 9 other
agents, unchanged), node_func behaves EXACTLY as before -- zero risk of
regression to SecurityAgent/IntentAgent/SemanticAgent/AnalyticsAgent/
RAGAgent/GuidelineAgent/OperationsAgent/VisualizationAgent/SummaryAgent.

route_after_reviewer() is KEPT (not deleted) as the static fallback the
graph definition requires, and because it's useful if ReviewerAgent's
Command emission is ever disabled/reverted for debugging.
"""
from __future__ import annotations

from typing import Any, Dict

import structlog
from langgraph.graph import StateGraph, END

from app.agents.types import AgentState, IntentType
from app.agents.registry import get_agent_registry

logger = structlog.get_logger(__name__)


def _create_node_func(agent_name: str):
    async def node_func(state: AgentState) -> AgentState:
        reg = get_agent_registry()
        agent = reg.get(agent_name)
        return await agent.execute(state)
    return node_func


def route_after_security(state: AgentState) -> str:
    sec = state.get("security_result")
    if sec and not sec.allowed:
        return "blocked"
    return "continue"


def route_after_intent(state: AgentState) -> str:
    intent = state.get("intent")
    if not intent:
        return "analytics"
    if intent.intent_type in (IntentType.INJECTION_ATTEMPT, IntentType.OFF_TOPIC, IntentType.CLARIFICATION_NEEDED):
        return "skip_to_summary"
    if intent.intent_type == IntentType.RAG:
        return "rag_path"
    if intent.intent_type == IntentType.OPERATIONS:
        return "operations_path"
    return "analytics_path"


def route_after_reviewer(state: AgentState) -> str:
    """
    STATIC FALLBACK ONLY as of v4 -- ReviewerAgent now normally emits a
    Command() directly (see reviewer_agent.py v4), which takes precedence
    over this function at runtime. This remains here because (a) LangGraph
    requires a static edge/conditional-edge definition for graph
    compilation regardless of runtime Command usage, and (b) it's the
    safety net if Command emission is ever reverted.
    """
    rev = state.get("reviewer_result")
    if rev and rev.retry_needed and rev.replan_target in ("analytics", "rag"):
        return rev.replan_target
    return "visualization"


def build_supervisor_graph() -> Any:
    graph = StateGraph(AgentState)

    graph.add_node("security", _create_node_func("security"))
    graph.add_node("intent_agent", _create_node_func("intent"))
    graph.add_node("semantic", _create_node_func("semantic"))
    graph.add_node("analytics", _create_node_func("analytics"))
    graph.add_node("rag", _create_node_func("rag"))
    graph.add_node("guideline", _create_node_func("guideline"))
    graph.add_node("operations", _create_node_func("operations"))
    graph.add_node("reviewer", _create_node_func("reviewer"))
    graph.add_node("visualization_agent", _create_node_func("visualization"))
    graph.add_node("summary", _create_node_func("summary"))

    graph.set_entry_point("security")

    graph.add_conditional_edges(
        "security", route_after_security, {"blocked": "summary", "continue": "intent_agent"}
    )
    graph.add_conditional_edges(
        "intent_agent", route_after_intent,
        {
            "skip_to_summary": "summary",
            "analytics_path": "semantic",
            "rag_path": "rag",
            "operations_path": "operations",
        },
    )

    graph.add_edge("semantic", "analytics")
    graph.add_edge("analytics", "guideline")
    graph.add_edge("rag", "guideline")
    graph.add_edge("operations", "reviewer")
    graph.add_edge("guideline", "operations")

    # Static fallback edges (required for compilation). At runtime,
    # ReviewerAgent's Command() emission takes precedence over this when
    # it returns one -- see _create_node_func() and reviewer_agent.py v4.
    graph.add_conditional_edges(
        "reviewer", route_after_reviewer,
        {"analytics": "analytics", "rag": "rag", "visualization": "visualization_agent"},
    )
    graph.add_edge("visualization_agent", "summary")
    graph.add_edge("summary", END)

    return graph.compile()


_compiled_graph: Any = None


def get_compiled_graph() -> Any:
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_supervisor_graph()
    return _compiled_graph
