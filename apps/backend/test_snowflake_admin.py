"""
Isolation test: connect using YOUR OWN account/password (ACCOUNTADMIN)
instead of opella_svc. If this works, the problem is specific to the
opella_svc user/password. If this ALSO fails the same way, the problem
is something broader (connector version, account identifier format,
or an account-wide policy we haven't found yet).
"""
import os

import snowflake.connector

conn = snowflake.connector.connect(
    account=os.environ["SNOWFLAKE_ACCOUNT"],
    user=os.environ["SNOWFLAKE_ADMIN_USER"],          # your own login
    password=os.environ["SNOWFLAKE_ADMIN_PASSWORD"],
    role="ACCOUNTADMIN",
)

cur = conn.cursor()
cur.execute("SELECT CURRENT_USER(), CURRENT_ROLE(), CURRENT_ACCOUNT()")
print("Connected as:", cur.fetchone())
conn.close()
