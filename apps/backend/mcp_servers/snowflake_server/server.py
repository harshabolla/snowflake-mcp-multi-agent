"""
Target path: apps/backend/mcp_servers/snowflake_server/server.py

Snowflake MCP Server — the ONLY process that ever touches real Snowflake
credentials. Runs as a separate subprocess over stdio (standard MCP
transport). Your FastAPI backend / AnalyticsAgent NEVER imports
snowflake.connector or sees SNOWFLAKE_PASSWORD directly when this path is
used — it only calls a named tool through MCPClient, which this server
executes on its behalf.

⚠️ IMPORTANT NAMING NOTE: this directory is named `mcp_servers/`, NOT
`mcp/` — naming it `mcp/` collides with the installed `mcp` pip package
itself (Python's import resolution finds the local folder first when
running `python -m mcp.snowflake_server.server` from this directory,
shadowing the real library and breaking `from mcp.server.mcpserver import
MCPServer` inside this very file). This was a real bug caught during
testing — always avoid naming local packages after third-party libraries
you import from within them.

Written against `mcp` package v2.3.0 (MCPServer / @mcp_server.tool()
decorator API) — verified working via actual subprocess testing.

Exposes exactly TWO governed tools: execute_readonly_query, test_connection.
Enforces read-only at this layer too (defense in depth — on top of
whatever SQLValidator already does upstream in the agent pipeline).

Run standalone for testing:
    python -m mcp_servers.snowflake_server.server
(it will sit silently waiting for stdio input — that's expected, Ctrl+C to stop)
"""
from __future__ import annotations

import json
import os

from mcp.server.mcpserver import MCPServer

mcp_server = MCPServer("snowflake-mcp-server")

_FORBIDDEN = ["INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE", "CREATE", "GRANT", "REVOKE", "MERGE"]


def _is_readonly(sql: str) -> bool:
    upper = sql.upper()
    if not (upper.strip().startswith("SELECT") or upper.strip().startswith("WITH")):
        return False
    return not any(kw in upper for kw in _FORBIDDEN)


def _get_connection():
    """
    Credentials read directly from environment variables — this process is
    launched as a subprocess by MCPClient, which explicitly passes the
    parent's `settings` values into the subprocess env (see app/mcp/client.py
    — relying on default subprocess env inheritance alone is NOT sufficient,
    since pydantic-settings' .env values are not real OS env vars).
    """
    import snowflake.connector

    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        password=os.environ["SNOWFLAKE_PASSWORD"],
        database=os.environ["SNOWFLAKE_DATABASE"],
        schema=os.environ.get("SNOWFLAKE_SCHEMA", "PUBLIC"),
        warehouse=os.environ["SNOWFLAKE_WAREHOUSE"],
        role=os.environ.get("SNOWFLAKE_ROLE") or None,
        client_session_keep_alive=False,
    )


@mcp_server.tool()
def execute_readonly_query(sql: str, max_rows: int = 1000) -> str:
    """Execute a read-only (SELECT/WITH only) SQL query against the governed Snowflake warehouse."""
    if not _is_readonly(sql):
        return json.dumps({"error": "REJECTED: Only read-only SELECT/WITH queries are permitted via this MCP tool."})

    conn = _get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(sql)
        columns = [desc[0] for desc in cursor.description]
        rows = cursor.fetchmany(max_rows)
        result_rows = [dict(zip(columns, r)) for r in rows]
        return json.dumps({"columns": columns, "rows": result_rows, "row_count": len(result_rows)}, default=str)
    finally:
        conn.close()


@mcp_server.tool()
def test_connection() -> str:
    """Verify Snowflake connectivity and return session identity info."""
    conn = _get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT current_user(), current_role(), current_warehouse(), current_database()")
        row = cursor.fetchone()
        return json.dumps({
            "status": "CONNECTED", "connected": True,
            "current_user": row[0], "current_role": row[1],
            "current_warehouse": row[2], "current_database": row[3],
        }, default=str)
    finally:
        conn.close()


if __name__ == "__main__":
    mcp_server.run(transport="stdio")
