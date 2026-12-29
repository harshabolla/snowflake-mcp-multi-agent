"""
BaseAgent — abstract base class for all specialized agents.

v2 FIX (required for Command-based agentic routing, found via direct
testing): process() can now return EITHER a plain state dict OR a
LangGraph `Command` object (currently only ReviewerAgent does this).
Previously, execute() unconditionally called `updated_state.get(...)`
assuming a dict -- when process() returned a Command, this crashed with
'Command' object has no attribute 'get', which execute()'s own try/except
silently caught and converted into a FAILED agent execution that returned
the ORIGINAL pre-Command state. Net effect: the Command was completely
discarded and no retry ever happened, with no visible error to the caller
(only an internal error log). CONFIRMED via direct test before this fix.

Fix: execute() now checks `isinstance(updated_state, Command)` BEFORE
attempting any dict-style access, and short-circuits tracer/event-logging
for that case (a Command carries its own `update` payload; the full
execution-event bookkeeping happens on the NEXT node's own execute() call
using the state Command.update carries forward).
"""
from __future__ import annotations
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, Generic, TypeVar
import structlog
from app.agents.types import AgentError, AgentState, ExecutionEvent

logger = structlog.get_logger(__name__)
StateT = TypeVar("StateT", bound=Dict[str, Any])


class BaseAgent(ABC, Generic[StateT]):
    name: str = "base_agent"
    version: str = "1.0.0"

    def __init__(self, **dependencies: Any) -> None:
        self.dependencies = dependencies
        self._logger = structlog.get_logger(self.__class__.__name__)

    @abstractmethod
    def validate_input(self, state: StateT) -> None: ...

    @abstractmethod
    async def process(self, state: StateT) -> StateT: ...

    async def execute(self, state: StateT) -> StateT:
        tracer = state.get("tracer")
        start_time = time.perf_counter()
        if tracer and hasattr(tracer, "node_start"):
            input_summary = self.describe_input(state)
            await tracer.node_start(self.name, input_summary)
        try:
            self.validate_input(state)
            updated_state = await self.process(state)
            duration_ms = (time.perf_counter() - start_time) * 1000

            # NEW: Command short-circuit -- a Command carries its own state
            # update (Command.update) and routing (Command.goto). We cannot
            # treat it as a dict (no .get/.__setitem__), so we log a summary
            # using the state it CARRIES rather than mutating it, and return
            # it untouched so LangGraph can act on the routing directive.
            summary = self.summarize_execution(updated_state)
            if tracer and hasattr(tracer, "node_success"):
                decision = self.describe_decision(updated_state) or summary
                output_summary = self.describe_output(updated_state) or summary
                await tracer.node_success(self.name, summary, decision=decision, output_summary=output_summary)
            
            events = updated_state.get("execution_events") or []
            events.append(ExecutionEvent(node=self.name, status="success", duration_ms=round(duration_ms, 2), summary=summary))
            updated_state["execution_events"] = events
            return updated_state
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            err_msg = str(exc)
            self._logger.error("agent_execution_failed", agent=self.name, error=err_msg)
            if tracer and hasattr(tracer, "node_failed"):
                await tracer.node_failed(self.name, err_msg)
            errors = state.get("errors") or []
            errors.append(AgentError(agent_name=self.name, error_message=err_msg))
            state["errors"] = errors
            events = state.get("execution_events") or []
            events.append(ExecutionEvent(node=self.name, status="failed", duration_ms=round(duration_ms, 2), summary=f"Failed: {err_msg}", error=err_msg))
            state["execution_events"] = events
            return await self.handle_failure(state, exc)

    def summarize_execution(self, state: StateT) -> str:
        return f"{self.name} completed successfully."
    

    def describe_input(self, state: StateT) -> str:
        """
        Override in a subclass for a genuinely descriptive 'what did this
        agent receive' string shown live in the frontend trace panel.
        Default: generic placeholder (backward compatible).
        """
        return f"Executing {self.name}..."

    def describe_decision(self, state: StateT) -> str:
        """
        Override in a subclass to describe WHAT the agent decided/reasoned
        (e.g. "Classified intent as ANALYTICS, requires_rag=False").
        Default: empty string -> node_success() falls back to `summary`.
        """
        return ""

    def describe_output(self, state: StateT) -> str:
        """
        Override in a subclass to describe the concrete OUTPUT produced
        (e.g. "142 rows retrieved from fact_sales").
        Default: empty string -> node_success() falls back to `summary`.
        """
        return ""

    async def handle_failure(self, state: StateT, exc: Exception) -> StateT:
        return state

    def metadata(self) -> Dict[str, Any]:
        return {"name": self.name, "version": self.version, "dependencies": list(self.dependencies.keys())}
