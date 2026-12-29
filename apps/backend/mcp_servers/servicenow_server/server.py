"""
Target path: apps/backend/mcp_servers/servicenow_server/server.py

ServiceNow MCP Server — the ONLY process that ever touches real ServiceNow
credentials. Same pattern as mcp_servers/snowflake_server/server.py.

DESIGN NOTE (found via testing, important): each MCP tool call spawns a
FRESH, stateless subprocess (same proven design that fixed Snowflake's
hanging bug). This means the server CANNOT hold in-memory state across
two separate calls (e.g. a "propose" call followed by a later "confirm"
call) — an earlier draft of this file tried exactly that and failed in
testing, because the confirm call's subprocess has no memory of what the
propose call's (separate, already-exited) subprocess stored.

CORRECT DESIGN: the server exposes tools that are each independently
SAFE to call, and the approve/reject GATE lives entirely in the backend's
ApprovalService (apps/backend/app/tools/servicenow_tools_mcp.py +
whatever ApprovalService/state machine you already have) — NOT inside
this server. The server's job is narrower: isolate credentials, enforce
read-only vs. write tool separation, and perform the actual ServiceNow
API call only when explicitly invoked with a `create_incident` tool call
that the backend only ever makes AFTER human approval.

Exposes:
  - search_incidents   (read-only, never requires approval)
  - get_incident        (read-only, never requires approval)
  - create_incident     (WRITE — the backend's ApprovalService is
                          responsible for calling this ONLY after a human
                          has approved; this server performs no
                          additional gating of its own beyond the
                          read-only/write tool split itself)

Falls back to an in-memory mock incident store when SERVICENOW_ADAPTER=mock
(or when SERVICENOW_INSTANCE/USERNAME/PASSWORD are not set).
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List

from mcp.server.mcpserver import MCPServer

mcp_server = MCPServer("servicenow-mcp-server")

# Mock data is persisted to a small JSON file, NOT an in-memory list.
# WHY: each MCP tool call spawns a fresh, stateless subprocess (proven
# necessary to fix Snowflake's hanging bug) — an in-memory list would
# silently reset on every single call, making local mock testing behave
# confusingly (e.g. "create" an incident, then immediately "search" for
# it and find nothing, because the search ran in a brand-new process).
# This file-backed approach only matters for SERVICENOW_ADAPTER=mock —
# real ServiceNow usage is entirely unaffected since ServiceNow itself is
# the persistent store in that case.
_MOCK_STORE_PATH = Path(__file__).parent / ".mock_incidents.json"

_SEED_INCIDENTS: List[Dict[str, Any]] = [
    {"ticket_id": "INC1001", "short_description": "Doliprane supply delay - France warehouse", "status": "In Progress"},
    {"ticket_id": "INC1002", "short_description": "India commercial sales decline investigation", "status": "Open"},
]


def _load_mock_incidents() -> List[Dict[str, Any]]:
    if _MOCK_STORE_PATH.exists():
        try:
            return json.loads(_MOCK_STORE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    _save_mock_incidents(_SEED_INCIDENTS)
    return list(_SEED_INCIDENTS)


def _save_mock_incidents(incidents: List[Dict[str, Any]]) -> None:
    _MOCK_STORE_PATH.write_text(json.dumps(incidents, indent=2), encoding="utf-8")


def _use_real_adapter() -> bool:
    adapter = os.environ.get("SERVICENOW_ADAPTER", "mock").lower()
    return (
        adapter == "real"
        and bool(os.environ.get("SERVICENOW_INSTANCE"))
        and bool(os.environ.get("SERVICENOW_USERNAME"))
        and bool(os.environ.get("SERVICENOW_PASSWORD"))
    )


def _real_search_incidents(query: str) -> List[Dict[str, Any]]:
    import httpx

    instance = os.environ["SERVICENOW_INSTANCE"].rstrip("/")
    url = f"{instance}/api/now/table/incident"
    resp = httpx.get(
        url,
        params={"sysparm_query": f"short_descriptionLIKE{query}", "sysparm_limit": 10},
        auth=(os.environ["SERVICENOW_USERNAME"], os.environ["SERVICENOW_PASSWORD"]),
        headers={"Accept": "application/json"},
        timeout=20.0,
    )
    resp.raise_for_status()
    results = resp.json().get("result", [])
    return [
        {"ticket_id": r.get("number"), "sys_id": r.get("sys_id"),
         "short_description": r.get("short_description", ""), "status": r.get("state", "")}
        for r in results
    ]


def _real_create_incident(short_description: str, description: str, urgency: str) -> Dict[str, Any]:
    import httpx

    instance = os.environ["SERVICENOW_INSTANCE"].rstrip("/")
    url = f"{instance}/api/now/table/incident"
    resp = httpx.post(
        url,
        json={"short_description": short_description, "description": description, "urgency": urgency},
        auth=(os.environ["SERVICENOW_USERNAME"], os.environ["SERVICENOW_PASSWORD"]),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        timeout=20.0,
    )
    resp.raise_for_status()
    data = resp.json()["result"]
    return {"ticket_id": data.get("number"), "sys_id": data.get("sys_id")}


@mcp_server.tool()
def search_incidents(query: str) -> str:
    """Search existing ServiceNow incidents. Read-only — never requires approval."""
    if _use_real_adapter():
        results = _real_search_incidents(query)
    else:
        incidents = _load_mock_incidents()
        results = [i for i in incidents if query.lower() in i.get("short_description", "").lower()]
    return json.dumps({"incidents": results, "count": len(results), "adapter": "real" if _use_real_adapter() else "mock"})


@mcp_server.tool()
def get_incident(ticket_id: str) -> str:
    """Fetch a single incident by ticket ID. Read-only — never requires approval."""
    if _use_real_adapter():
        results = _real_search_incidents(ticket_id)
        match = next((i for i in results if i["ticket_id"] == ticket_id), None)
    else:
        incidents = _load_mock_incidents()
        match = next((i for i in incidents if i["ticket_id"] == ticket_id), None)

    if match is None:
        return json.dumps({"error": f"Incident '{ticket_id}' not found."})
    return json.dumps(match)


@mcp_server.tool()
def create_incident(short_description: str, description: str = "", urgency: str = "3") -> str:
    """
    WRITE operation — actually creates the incident. The backend's
    ApprovalService must be the ONLY caller of this tool, and must only
    call it after a human has explicitly approved the action. This server
    performs no independent approval gating (it cannot — see module
    docstring re: stateless per-call subprocesses); the gate lives
    entirely in the backend's approval state machine.
    """
    if _use_real_adapter():
        result = _real_create_incident(short_description, description, urgency)
    else:
        incidents = _load_mock_incidents()
        ticket_id = f"INC{1003 + len(incidents)}"
        record = {"ticket_id": ticket_id, "short_description": short_description, "status": "Open"}
        incidents.append(record)
        _save_mock_incidents(incidents)
        result = {"ticket_id": ticket_id, "sys_id": uuid.uuid4().hex}

    return json.dumps({"status": "executed", "adapter": "real" if _use_real_adapter() else "mock", **result})


if __name__ == "__main__":
    mcp_server.run(transport="stdio")
