"""
Target path: apps/backend/app/tools/servicenow_tools_mcp.py

ServiceNow Tools — MCP-routed version
========================================
Drop-in alternative to your existing app/tools/servicenow_tools.py
(direct/mock version) — same tool surface, but every ServiceNow operation
now routes through the MCP server subprocess instead of touching
ServiceNow (or the in-memory mock) from inside your main FastAPI process.

APPROVAL GATE LOCATION (important, found via testing): the propose/confirm
split does NOT live inside the MCP server — MCP tool calls are stateless,
one-shot subprocesses (proven necessary to fix Snowflake's hanging bug),
so a server-side "pending proposals" dict cannot survive between two
separate calls. The gate lives here, in CreateIncidentTool, which ONLY
ever registers an intent with your existing ApprovalService (unchanged
from your original design) — the actual MCP `create_incident` call is
made exclusively by ApprovalService.approve_and_execute(), which your
API layer only invokes after a human clicks Approve in the UI.
"""
from __future__ import annotations

from typing import Any, Dict

import structlog

logger = structlog.get_logger(__name__)


class SearchIncidentsTool:
    """Read-only — never requires approval. Routes through MCP."""

    async def execute(self, query: str) -> Dict[str, Any]:
        from app.mcp.client import get_mcp_client

        client = get_mcp_client()
        return await client.call_servicenow_tool("search_incidents", {"query": query})


class GetIncidentTool:
    """Read-only — never requires approval. Routes through MCP."""

    async def execute(self, ticket_id: str) -> Dict[str, Any]:
        from app.mcp.client import get_mcp_client

        client = get_mcp_client()
        return await client.call_servicenow_tool("get_incident", {"ticket_id": ticket_id})


class CreateIncidentTool:
    """
    WRITE operation — always requires human approval. This tool does NOT
    call the MCP server at all. It only registers a ProposedAction with
    your ApprovalService (status=PENDING_APPROVAL) — exactly like your
    original direct/mock design. The actual MCP `create_incident` call
    happens exclusively inside ApprovalService.approve_and_execute(),
    which your API layer calls only after a human approves.
    """

    def __init__(self, approval_service=None) -> None:
        self._approval_service = approval_service

    async def execute(self, short_description: str, description: str = "", urgency: str = "3") -> Dict[str, Any]:
        from app.tools.servicenow_tools import get_approval_service  # your existing ApprovalService

        service = self._approval_service or get_approval_service()
        action = service.propose(
            action_type="create_incident",
            title=f"Create ServiceNow incident: {short_description}",
            description=description or short_description,
            payload={"short_description": short_description, "description": description, "urgency": urgency},
            risk_level="medium" if urgency != "1" else "high",
        )
        logger.info("servicenow_incident_proposed", action_id=action.action_id)
        return {
            "action_id": action.action_id,
            "status": action.status.value,
            "message": "Action proposed — awaiting human approval before execution via MCP.",
        }


async def execute_incident_creation_via_mcp(short_description: str, description: str, urgency: str) -> Dict[str, Any]:
    """
    Called ONLY by ApprovalService.approve_and_execute() after explicit
    human approval. This is the ONE place in the entire backend that
    actually invokes the MCP server's `create_incident` tool — the
    write operation genuinely cannot happen anywhere else in the codebase
    without going through this function.
    """
    from app.mcp.client import get_mcp_client

    client = get_mcp_client()
    result = await client.call_servicenow_tool(
        "create_incident",
        {"short_description": short_description, "description": description, "urgency": urgency},
    )
    logger.info("servicenow_incident_created_via_mcp", result=result)
    return result
