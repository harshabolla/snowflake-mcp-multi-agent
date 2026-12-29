"""
Quick standalone Snowflake connectivity test.
Run with: python test_snowflake_connection.py

Avoids PowerShell's multi-line `python -c "..."` entirely, which is
fragile and prone to invisible character corruption (e.g. non-breaking
spaces silently inserted on paste) — writing a real .py file sidesteps
that whole class of problem.
"""
import os

import snowflake.connector

conn = snowflake.connector.connect(
    account=os.environ["SNOWFLAKE_ACCOUNT"],   # confirmed exact "Account identifier" from Snowsight Admin panel
    user=os.environ["SNOWFLAKE_USER"],
    password=os.environ["SNOWFLAKE_PASSWORD"],   # must match EXACTLY what you set via ALTER USER / CREATE USER in Snowsight
    database="OPELLA_DW",
    schema="PUBLIC",
    warehouse="OPELLA_WH",
    role="OPELLA_READONLY_ROLE",
)

cur = conn.cursor()
cur.execute("SELECT COUNT(*) FROM fact_sales")
print("fact_sales row count:", cur.fetchone())

cur.execute("SELECT CURRENT_ACCOUNT(), CURRENT_REGION(), CURRENT_USER(), CURRENT_ROLE()")
print("Connection details:", cur.fetchone())

conn.close()
print("Connection closed successfully.")
