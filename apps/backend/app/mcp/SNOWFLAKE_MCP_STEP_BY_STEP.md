# Connecting Snowflake Through MCP — Step by Step

This is the concrete, runnable path to go from "no Snowflake connection"
to "agents querying Snowflake through a governed MCP tool server."

---

## Step 1 — Get Snowflake access

If you don't already have an account:
- Sign up for a free trial at signup.snowflake.com, OR
- Use your organization's existing Snowflake account if available.

You need these 6 values (write them down, you'll need them in Step 3):
```
SNOWFLAKE_ACCOUNT    e.g. xy12345.ap-south-1
SNOWFLAKE_USER
SNOWFLAKE_PASSWORD
SNOWFLAKE_DATABASE
SNOWFLAKE_SCHEMA
SNOWFLAKE_WAREHOUSE
```

## Step 2 — Create a dedicated READ-ONLY role (critical — do not skip)

In Snowsight, replace the password placeholder with a unique password, then run the SQL as ACCOUNTADMIN:
```sql
CREATE ROLE IF NOT EXISTS OPELLA_READONLY_ROLE;

GRANT USAGE ON WAREHOUSE OPELLA_WH TO ROLE OPELLA_READONLY_ROLE;
GRANT USAGE ON DATABASE OPELLA_DW TO ROLE OPELLA_READONLY_ROLE;
GRANT USAGE ON SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_READONLY_ROLE;
GRANT SELECT ON ALL TABLES IN SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_READONLY_ROLE;
GRANT SELECT ON FUTURE TABLES IN SCHEMA OPELLA_DW.PUBLIC TO ROLE OPELLA_READONLY_ROLE;

-- Create (or reuse) a service user and bind it to this role
CREATE USER IF NOT EXISTS opella_svc PASSWORD = 'REPLACE_WITH_MCP_USER_PASSWORD'
  DEFAULT_ROLE = OPELLA_READONLY_ROLE
  DEFAULT_WAREHOUSE = OPELLA_WH;

GRANT ROLE OPELLA_READONLY_ROLE TO USER opella_svc;
```
Why this matters: this role has **zero write privileges** at the database
level — a defense-in-depth layer underneath the application's SQL
validator, so even a validator bug or a compromised prompt can't actually
mutate data. Never use your personal ACCOUNTADMIN credentials in the app.

## Step 3 — Install dependencies
```bash
cd apps/backend
pip install mcp snowflake-connector-python
```

## Step 4 — Add the MCP server file

Copy `snowflake_mcp_server.py` (provided) to:
```
apps/backend/mcp/snowflake_server/server.py
```

## Step 5 — Set environment variables

In `apps/backend/.env`:
```
SNOWFLAKE_ACCOUNT=xy12345.ap-south-1
SNOWFLAKE_USER=opella_svc
SNOWFLAKE_PASSWORD=the_password_you_set_in_step_2
SNOWFLAKE_DATABASE=OPELLA_DW
SNOWFLAKE_SCHEMA=PUBLIC
SNOWFLAKE_WAREHOUSE=OPELLA_WH
SNOWFLAKE_ROLE=OPELLA_READONLY_ROLE
WAREHOUSE_ADAPTER=snowflake
```

## Step 6 — Test the MCP server standalone (before wiring into the app)

```bash
cd apps/backend
python -m mcp.snowflake_server.server
```
This starts the server listening on stdio. It won't print anything visible
(stdio-based protocols are silent until a client connects) — that's
expected. Press Ctrl+C to stop; this step just confirms there's no import
or connection error.

If it crashes immediately, the error will tell you which env var is
missing or whether Snowflake rejected the credentials — fix that before
proceeding.

## Step 7 — Wire the MCP server into `mcp/client.py`

Find `MCPClient`'s dispatch logic (the part that lazily imports
`snowflake_server`) and confirm/add a server-launch method, e.g.:
```python
import subprocess
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def _get_snowflake_session(self):
    if self._snowflake_session is None:
        params = StdioServerParameters(
            command="python",
            args=["-m", "mcp.snowflake_server.server"],
        )
        self._snowflake_stdio_ctx = stdio_client(params)
        read, write = await self._snowflake_stdio_ctx.__aenter__()
        self._snowflake_session = ClientSession(read, write)
        await self._snowflake_session.__aenter__()
        await self._snowflake_session.initialize()
    return self._snowflake_session

async def call_snowflake_tool(self, tool_name: str, arguments: dict):
    session = await self._get_snowflake_session()
    result = await session.call_tool(tool_name, arguments)
    return result.content
```

## Step 8 — Update `app/tools/snowflake_tools.py`

Change `ExecuteReadOnlyQueryTool.execute()` to call through MCP instead of
(or in addition to) direct `WarehouseClient` access:
```python
async def execute(self, sql: str, limit: int = 500) -> dict:
    from app.mcp.client import get_mcp_client
    client = get_mcp_client()
    result = await client.call_snowflake_tool(
        "execute_readonly_query", {"sql": sql, "limit": limit}
    )
    return result
```
(Keep the existing `validate_sql()` call BEFORE this — the MCP server
re-validates independently as defense-in-depth, but the app-level
validator should still run first so rejected queries never even reach the
subprocess.)

## Step 9 — End-to-end test
```bash
python -c "
import asyncio
from app.mcp.client import get_mcp_client

async def test():
    client = get_mcp_client()
    result = await client.call_snowflake_tool(
        'execute_readonly_query',
        {'sql': 'SELECT CURRENT_DATE() AS today', 'limit': 1}
    )
    print(result)

asyncio.run(test())
"
```
Expect a result containing today's date — confirms the full chain (app ->
MCPClient -> subprocess -> Snowflake -> back) works.

## Step 10 — Verify governance is actually enforced
Try to sneak a write through the tool as a sanity check:
```bash
python -c "
import asyncio
from app.mcp.client import get_mcp_client

async def test():
    client = get_mcp_client()
    result = await client.call_snowflake_tool(
        'execute_readonly_query',
        {'sql': 'DELETE FROM fact_sales WHERE 1=1'}
    )
    print(result)

asyncio.run(test())
"
```
Expect: `"REJECTED: Only read-only SELECT/WITH queries are permitted..."`
— confirming the MCP server's own guard fires even if something upstream
failed to catch it.
