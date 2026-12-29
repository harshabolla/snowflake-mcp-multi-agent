"""
Observability — Execution Tracer
=================================
Every request gets a trace ID. Each agent node reports its status.
Emits structured events that are streamed to the frontend via SSE.

v2 MERGE: added input_summary/decision/tool_calls/output_summary to
TraceEvent + to_dict(), and a new tool_call() method on RequestTracer so
agents can stream a REAL tool invocation (name, parameters, result,
duration) mid-execution — accumulating onto the CURRENT in-flight event
for that node, then re-emitting via the SAME callback mechanism
node_start/node_success already use. This preserves 100% of the original
file's behavior (dataclass shape, callback list, duration calculation,
token/latency tracking) — purely additive.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable, Optional

import structlog

logger = structlog.get_logger(__name__)


@dataclass
class TraceEvent:
    trace_id: str
    node: str
    status: str  # waiting | running | success | failed | skipped
    timestamp: str
    duration_ms: float | None = None
    summary: str = ""
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    # NEW fields (all optional, default empty — fully backward compatible
    # with any code constructing a TraceEvent without them):
    input_summary: str = ""
    decision: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    output_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "node": self.node,
            "status": self.status,
            "timestamp": self.timestamp,
            "duration_ms": self.duration_ms,
            "summary": self.summary,
            "error": self.error,
            # metadata excluded — may contain internal details
            # NEW — safe to expose, these are the human-readable trace fields:
            "input_summary": self.input_summary,
            "decision": self.decision,
            "tool_calls": self.tool_calls,
            "output_summary": self.output_summary,
        }


class RequestTracer:
    """
    Tracks execution across all pipeline nodes for a single request.
    """

    def __init__(self) -> None:
        self.trace_id: str = str(uuid.uuid4())[:8].upper()
        self._events: list[TraceEvent] = []
        self._callbacks: list[Callable[[TraceEvent], Awaitable[None]]] = []
        self._start_times: dict[str, float] = {}
        self._total_tokens: int = 0
        self._total_latency_ms: float = 0.0
        # NEW: accumulates tool_calls per node between node_start and the
        # eventual node_success/node_failed, so multiple tool_call()
        # invocations for the same node build up a list (e.g. a RAG search
        # followed by a rerank call, both under "rag").
        self._pending_tool_calls: dict[str, list[dict[str, Any]]] = {}
        # NEW: tracks the most recent input_summary passed to node_start,
        # so it can be echoed back on the final success/failed event too
        # (keeps the full picture on ONE event for simpler frontend state).
        self._pending_input_summary: dict[str, str] = {}

    def add_callback(self, cb: Callable[[TraceEvent], Awaitable[None]]) -> None:
        self._callbacks.append(cb)

    async def _emit(self, event: TraceEvent) -> None:
        self._events.append(event)
        logger.info("trace_event", trace_id=self.trace_id, node=event.node, status=event.status)
        for cb in self._callbacks:
            try:
                await cb(event)
            except Exception:
                pass

    async def node_start(self, node: str, summary: str = "") -> None:
        self._start_times[node] = time.perf_counter()
        self._pending_tool_calls[node] = []
        self._pending_input_summary[node] = summary
        ts = _iso_now()
        await self._emit(TraceEvent(
            trace_id=self.trace_id,
            node=node,
            status="running",
            timestamp=ts,
            summary=summary,
            input_summary=summary,
        ))

    async def tool_call(
        self,
        node: str,
        tool_name: str,
        parameters: Optional[dict[str, Any]] = None,
        result_summary: str = "",
        duration_ms: Optional[float] = None,
        status: str = "success",
    ) -> None:
        """
        NEW — call this from WITHIN an agent's process() method around a
        real tool/warehouse/retrieval invocation so the frontend sees it
        live. Appends to this node's pending tool_calls list and re-emits
        a "running" event carrying the updated list, using the SAME
        callback/SSE path node_start/node_success already use — no new
        wiring needed in chat.py beyond what already drains events via
        add_callback().

        Example (inside AnalyticsAgent.process()):
            start = time.perf_counter()
            exec_res = await self.warehouse.execute_query(sql, max_rows=1000)
            await tracer.tool_call(
                "analytics", "warehouse.execute_query",
                parameters={"sql": sql[:200]},
                result_summary=f"{exec_res['row_count']} rows in {exec_res['execution_time_ms']:.0f}ms",
                duration_ms=(time.perf_counter() - start) * 1000,
            )
        """
        call_record = {
            "tool_name": tool_name,
            "parameters": parameters or {},
            "result_summary": result_summary,
            "duration_ms": round(duration_ms, 1) if duration_ms is not None else None,
            "status": status,
        }
        self._pending_tool_calls.setdefault(node, []).append(call_record)

        await self._emit(TraceEvent(
            trace_id=self.trace_id,
            node=node,
            status="running",
            timestamp=_iso_now(),
            summary=self._pending_input_summary.get(node, ""),
            input_summary=self._pending_input_summary.get(node, ""),
            tool_calls=list(self._pending_tool_calls.get(node, [])),
        ))

    async def node_success(
        self,
        node: str,
        summary: str = "",
        metadata: dict | None = None,
        decision: str = "",
        output_summary: str = "",
    ) -> None:
        duration = self._calc_duration(node)
        self._total_latency_ms += duration or 0
        accumulated_tools = self._pending_tool_calls.pop(node, [])
        input_summary = self._pending_input_summary.pop(node, "")
        await self._emit(TraceEvent(
            trace_id=self.trace_id,
            node=node,
            status="success",
            timestamp=_iso_now(),
            duration_ms=duration,
            summary=summary,
            metadata=metadata or {},
            input_summary=input_summary,
            decision=decision or summary,
            tool_calls=accumulated_tools,
            output_summary=output_summary or summary,
        ))

    async def node_failed(self, node: str, error: str, summary: str = "") -> None:
        duration = self._calc_duration(node)
        accumulated_tools = self._pending_tool_calls.pop(node, [])
        input_summary = self._pending_input_summary.pop(node, "")
        await self._emit(TraceEvent(
            trace_id=self.trace_id,
            node=node,
            status="failed",
            timestamp=_iso_now(),
            duration_ms=duration,
            summary=summary,
            error=error,
            input_summary=input_summary,
            tool_calls=accumulated_tools,
        ))

    async def node_skipped(self, node: str, reason: str = "") -> None:
        self._pending_tool_calls.pop(node, None)
        self._pending_input_summary.pop(node, None)
        await self._emit(TraceEvent(
            trace_id=self.trace_id,
            node=node,
            status="skipped",
            timestamp=_iso_now(),
            summary=reason,
        ))

    def _calc_duration(self, node: str) -> float | None:
        start = self._start_times.pop(node, None)
        if start is None:
            return None
        return round((time.perf_counter() - start) * 1000, 1)

    def record_tokens(self, tokens: int) -> None:
        self._total_tokens += tokens

    def get_summary(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "total_tokens": self._total_tokens,
            "total_latency_ms": round(self._total_latency_ms, 1),
            "nodes_executed": len(self._events),
        }

    def get_events(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self._events]


def _iso_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
