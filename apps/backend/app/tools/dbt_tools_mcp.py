"""
Target path: apps/backend/app/tools/dbt_tools_mcp.py

dbt Tools — MCP-routed version
==================================
Drop-in alternative to your existing GetModelLineageTool (the one reading
target/manifest.json directly in-process). This version routes the same
read through the MCP server subprocess instead — consistent with how
Snowflake and ServiceNow access now work, even though dbt's "credentials"
are really just a project directory path, not secrets.
"""
from __future__ import annotations

from typing import Any, Dict

import structlog

logger = structlog.get_logger(__name__)


class GetModelLineageTool:
    """Matches your existing tool's call signature:
    await tool.execute(model_name='fct_sales_monthly')"""

    async def execute(self, model_name: str) -> Dict[str, Any]:
        from app.mcp.client import get_mcp_client

        client = get_mcp_client()
        return await client.call_dbt_tool("get_model_lineage", {"model_name": model_name})


class ListModelsTool:
    async def execute(self) -> Dict[str, Any]:
        from app.mcp.client import get_mcp_client

        client = get_mcp_client()
        return await client.call_dbt_tool("list_models", {})


class GetTestResultsTool:
    async def execute(self, model_name: str) -> Dict[str, Any]:
        from app.mcp.client import get_mcp_client

        client = get_mcp_client()
        return await client.call_dbt_tool("get_test_results", {"model_name": model_name})
