"""
Target path: apps/backend/app/mcp/client.py   (REPLACE)

MCPClient v5 — adds dbt alongside Snowflake and ServiceNow
===============================================================
Same proven single-`async with`-block subprocess lifecycle, now with a
THIRD named wrapper (call_dbt_tool) reusing the identical, already
battle-tested `_call_tool()` core. No new transport logic needed — dbt's
MCP server just happens to not need Snowflake/ServiceNow-style
credentials, only a DBT_PROJECT_DIR path.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional

import structlog

logger = structlog.get_logger(__name__)

DEFAULT_MCP_TIMEOUT_SECONDS = 120.0


class MCPClient:
    """Spawns a fresh MCP server subprocess per tool call. One subprocess
    lifecycle implementation, reused across every MCP server this backend
    talks to (Snowflake, ServiceNow, dbt, future additions)."""

    async def _call_tool(
        self,
        module_path: str,
        env_overrides: Dict[str, str],
        tool_name: str,
        arguments: Dict[str, Any],
        timeout: float = DEFAULT_MCP_TIMEOUT_SECONDS,
        server_label: str = "mcp_server",
    ) -> Any:
        import asyncio

        async def _run() -> Any:
            from mcp import ClientSession, StdioServerParameters, stdio_client
            import os
            import sys

            subprocess_env = dict(os.environ)
            subprocess_env.update(env_overrides)

            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", module_path],
                env=subprocess_env,
            )

            t_handshake_start = time.monotonic()
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    handshake_elapsed = time.monotonic() - t_handshake_start
                    logger.info("mcp_handshake_completed", server=server_label, seconds=round(handshake_elapsed, 1))

                    t_call_start = time.monotonic()
                    logger.info("mcp_tool_call_starting", server=server_label, tool=tool_name)
                    result = await session.call_tool(tool_name, arguments)
                    call_elapsed = time.monotonic() - t_call_start
                    logger.info(
                        "mcp_tool_call_completed", server=server_label, tool=tool_name, seconds=round(call_elapsed, 1)
                    )
                    return result

        overall_start = time.monotonic()
        logger.info("mcp_tool_call_timeout_used", server=server_label, tool=tool_name, timeout_secs=timeout)
        try:
            result = await asyncio.wait_for(_run(), timeout=timeout)
        except asyncio.TimeoutError:
            elapsed = time.monotonic() - overall_start
            logger.error("mcp_tool_call_timed_out", server=server_label, tool=tool_name, seconds=round(elapsed, 1))
            raise RuntimeError(
                f"MCP tool call '{tool_name}' on server '{server_label}' did not complete "
                f"within {timeout}s (elapsed: {elapsed:.1f}s). The subprocess has been "
                f"terminated via cancellation."
            )

        return self._parse_result(result)

    async def call_snowflake_tool(
        self, tool_name: str, arguments: Dict[str, Any], timeout: float = DEFAULT_MCP_TIMEOUT_SECONDS
    ) -> Any:
        from app.core.config import settings

        env_overrides = {
            "SNOWFLAKE_ACCOUNT": settings.SNOWFLAKE_ACCOUNT or "",
            "SNOWFLAKE_USER": settings.SNOWFLAKE_USER or "",
            "SNOWFLAKE_PASSWORD": settings.SNOWFLAKE_PASSWORD or "",
            "SNOWFLAKE_DATABASE": settings.SNOWFLAKE_DATABASE or "",
            "SNOWFLAKE_SCHEMA": settings.SNOWFLAKE_SCHEMA or "PUBLIC",
            "SNOWFLAKE_WAREHOUSE": settings.SNOWFLAKE_WAREHOUSE or "",
            "SNOWFLAKE_ROLE": settings.SNOWFLAKE_ROLE or "",
        }
        return await self._call_tool(
            "mcp_servers.snowflake_server.server", env_overrides, tool_name, arguments,
            timeout=timeout, server_label="snowflake",
        )

    async def call_servicenow_tool(
        self, tool_name: str, arguments: Dict[str, Any], timeout: float = DEFAULT_MCP_TIMEOUT_SECONDS
    ) -> Any:
        from app.core.config import settings

        env_overrides = {
            "SERVICENOW_ADAPTER": getattr(settings, "SERVICENOW_ADAPTER", "mock") or "mock",
            "SERVICENOW_INSTANCE": getattr(settings, "SERVICENOW_INSTANCE", "") or "",
            "SERVICENOW_USERNAME": getattr(settings, "SERVICENOW_USERNAME", "") or "",
            "SERVICENOW_PASSWORD": getattr(settings, "SERVICENOW_PASSWORD", "") or "",
        }
        return await self._call_tool(
            "mcp_servers.servicenow_server.server", env_overrides, tool_name, arguments,
            timeout=timeout, server_label="servicenow",
        )

    async def call_dbt_tool(
        self, tool_name: str, arguments: Dict[str, Any], timeout: float = 30.0
    ) -> Any:
        """
        dbt's MCP server only reads already-generated local files
        (manifest.json / run_results.json) — no network credentials
        needed, no Snowflake/ServiceNow-style latency, so a much shorter
        default timeout (30s) is appropriate here.
        """
        from app.core.config import settings

        env_overrides = {
            "DBT_PROJECT_DIR": getattr(settings, "DBT_PROJECT_DIR", "./dbt") or "./dbt",
        }
        return await self._call_tool(
            "mcp_servers.dbt_server.server", env_overrides, tool_name, arguments,
            timeout=timeout, server_label="dbt",
        )

    @staticmethod
    def _parse_result(result: Any) -> Any:
        if hasattr(result, "content") and result.content:
            text = result.content[0].text
            try:
                return json.loads(text)
            except (json.JSONDecodeError, AttributeError):
                return {"raw": text}
        return result

    async def close_all(self) -> None:
        """No-op — each call owns its full subprocess lifecycle independently."""
        pass


_mcp_client: Optional[MCPClient] = None


def get_mcp_client() -> MCPClient:
    global _mcp_client
    if _mcp_client is None:
        _mcp_client = MCPClient()
    return _mcp_client
