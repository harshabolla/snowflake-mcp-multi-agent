"""
Target path: apps/backend/app/data/mcp_snowflake_adapter.py   (REPLACE — DELETE OLD FILE FIRST)

MCPSnowflakeAdapter v3 — generous explicit timeout, no ambiguity
=====================================================================
v2 fixed the double-timeout race (confirmed working — you now get ONE
clean RuntimeError instead of a nested CancelledError mess). This v3
change is purely about the timeout VALUE: your environment has shown
highly variable Snowflake connection latency across different runs
(30s in one test, 17s handshake + 62s tool call in another) — rather
than keep tuning a moving target, this sets a deliberately generous
120s ceiling with the timeout value EXPLICITLY logged at call time so
there is zero ambiguity about what value is actually being used.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List

import structlog

from app.data.warehouse_client import WarehouseClient, WarehouseStatus

logger = structlog.get_logger(__name__)

_FORBIDDEN = ["INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE", "CREATE", "GRANT", "REVOKE", "MERGE"]

# Single source of truth for the timeout value — change ONLY here.
DEFAULT_MCP_TIMEOUT_SECONDS = 120.0


class MCPSnowflakeAdapter(WarehouseClient):
    adapter_name = "SNOWFLAKE_MCP"
    disclaimer = "Connected to Enterprise Snowflake Analytics Warehouse via governed MCP tool server."

    def __init__(self) -> None:
        from app.core.config import settings

        self.account = settings.SNOWFLAKE_ACCOUNT or ""
        self.database = settings.SNOWFLAKE_DATABASE or ""
        self.schema = settings.SNOWFLAKE_SCHEMA or "PUBLIC"
        self.warehouse = settings.SNOWFLAKE_WAREHOUSE or ""

        if not (settings.SNOWFLAKE_ACCOUNT and settings.SNOWFLAKE_USER and settings.SNOWFLAKE_PASSWORD):
            self.status = WarehouseStatus.UNAVAILABLE
        else:
            self.status = WarehouseStatus.REAL

    async def initialize(self) -> None:
        if self.status != WarehouseStatus.REAL:
            logger.warning("mcp_snowflake_credentials_missing")
            return
        logger.info("mcp_snowflake_adapter_initialized", account=self.account, database=self.database)

    async def test_connection(self) -> Dict[str, Any]:
        if self.status != WarehouseStatus.REAL:
            return {
                "status": "UNAVAILABLE", "connected": False,
                "error": "Snowflake credentials are not configured.",
            }
        try:
            from app.mcp.client import get_mcp_client
            client = get_mcp_client()
            logger.info("mcp_test_connection_timeout_used", timeout=DEFAULT_MCP_TIMEOUT_SECONDS)
            result = await client.call_snowflake_tool("test_connection", {}, timeout=DEFAULT_MCP_TIMEOUT_SECONDS)
            if "error" in result:
                return {"status": "FAILED", "connected": False, "error": result["error"]}
            return result
        except RuntimeError as e:
            logger.error("mcp_snowflake_connection_test_failed", error=str(e))
            return {"status": "FAILED", "connected": False, "error": str(e)}

    async def execute_query(
        self, sql: str, max_rows: int = 1000, timeout_secs: float = DEFAULT_MCP_TIMEOUT_SECONDS
    ) -> Dict[str, Any]:
        """
        Routes the query through the MCP tool server subprocess instead of
        connecting to Snowflake directly in this process. Single timeout
        layer owned entirely by client.call_snowflake_tool() — this method
        just passes timeout_secs straight through, explicitly logged below
        so there is never ambiguity about what value was actually used.
        """
        upper_sql = sql.upper()
        for kw in _FORBIDDEN:
            if kw in upper_sql:
                raise PermissionError(f"Query rejected before reaching MCP: destructive keyword '{kw}' detected.")

        if self.status != WarehouseStatus.REAL:
            raise RuntimeError("Cannot execute query: Snowflake credentials are not configured.")

        from app.mcp.client import get_mcp_client

        client = get_mcp_client()
        start_time = time.perf_counter()

        logger.info("mcp_execute_query_timeout_used", timeout_secs=timeout_secs, sql_preview=sql[:80])

        result = await client.call_snowflake_tool(
            "execute_readonly_query", {"sql": sql, "max_rows": max_rows}, timeout=timeout_secs
        )

        if isinstance(result, dict) and "error" in result:
            raise PermissionError(result["error"])

        result["execution_time_ms"] = (time.perf_counter() - start_time) * 1000
        result["adapter"] = "SNOWFLAKE_MCP"
        result["status"] = "REAL"
        return result

    async def get_schema(self) -> Dict[str, List[str]]:
        if self.status != WarehouseStatus.REAL:
            return {}
        result = await self.execute_query(
            f"SELECT table_name, column_name FROM information_schema.columns "
            f"WHERE table_schema='{self.schema.upper()}'",
            max_rows=5000,
        )
        schema: Dict[str, List[str]] = {}
        for row in result.get("rows", []):
            t_name = row.get("TABLE_NAME", "").lower()
            c_name = row.get("COLUMN_NAME", "").lower()
            if t_name:
                schema.setdefault(t_name, []).append(c_name)
        return schema

    def get_status(self) -> Dict[str, Any]:
        return {
            "adapter": self.adapter_name,
            "status": self.status.value,
            "account": self.account or "NOT_CONFIGURED",
            "database": self.database or "NOT_CONFIGURED",
            "schema": self.schema,
            "warehouse": self.warehouse or "NOT_CONFIGURED",
            "disclaimer": self.disclaimer,
        }
