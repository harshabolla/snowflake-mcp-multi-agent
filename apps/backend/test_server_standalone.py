"""
Isolation test: runs the Snowflake MCP server's connection logic DIRECTLY,
bypassing the MCP protocol/subprocess/stdio layer entirely. This tells us
definitively whether the subprocess's own snowflake.connector.connect()
call is what's hanging, or whether the problem is specifically in the
MCP stdio/subprocess communication layer itself.

Run from apps/backend/:
    python test_server_standalone.py
"""
import os
import sys
import time

# Manually set the same env vars the MCP subprocess would receive,
# so this test is apples-to-apples with what the real subprocess sees.
from app.core.config import settings

os.environ["SNOWFLAKE_ACCOUNT"] = settings.SNOWFLAKE_ACCOUNT or ""
os.environ["SNOWFLAKE_USER"] = settings.SNOWFLAKE_USER or ""
os.environ["SNOWFLAKE_PASSWORD"] = settings.SNOWFLAKE_PASSWORD or ""
os.environ["SNOWFLAKE_DATABASE"] = settings.SNOWFLAKE_DATABASE or ""
os.environ["SNOWFLAKE_SCHEMA"] = settings.SNOWFLAKE_SCHEMA or "PUBLIC"
os.environ["SNOWFLAKE_WAREHOUSE"] = settings.SNOWFLAKE_WAREHOUSE or ""
os.environ["SNOWFLAKE_ROLE"] = settings.SNOWFLAKE_ROLE or ""

print("Testing direct Snowflake connection using the SAME env-var-based")
print("logic the MCP server's _get_connection() uses (no MCP/subprocess layer at all)...")
print()

start = time.monotonic()

import snowflake.connector

conn = snowflake.connector.connect(
    account=os.environ["SNOWFLAKE_ACCOUNT"],
    user=os.environ["SNOWFLAKE_USER"],
    password=os.environ["SNOWFLAKE_PASSWORD"],
    database=os.environ["SNOWFLAKE_DATABASE"],
    schema=os.environ.get("SNOWFLAKE_SCHEMA", "PUBLIC"),
    warehouse=os.environ["SNOWFLAKE_WAREHOUSE"],
    role=os.environ.get("SNOWFLAKE_ROLE") or None,
    client_session_keep_alive=False,
)

elapsed = time.monotonic() - start
print(f"Connected in {elapsed:.2f}s")

cursor = conn.cursor()
cursor.execute("SELECT COUNT(*) FROM fact_sales")
print("Result:", cursor.fetchone())

conn.close()
print()
print("PASS: env-var-based connection works fine OUTSIDE the MCP subprocess layer.")
print("If this succeeds quickly but the MCP path still hangs, the problem is")
print("specifically in MCP's stdio subprocess communication, not Snowflake itself.")
