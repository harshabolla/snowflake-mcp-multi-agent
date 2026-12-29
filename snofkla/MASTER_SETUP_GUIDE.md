# Opella AI Decision Cockpit — Snowflake, ServiceNow, dbt: Complete Setup

## Part 1 — Snowflake

### 1.1 Get an account
Sign up free at signup.snowflake.com if you don't have one (30-day trial,
no credit card for trial tier). Pick any cloud region close to you.

### 1.2 Run the setup SQL (in order)
Open **Snowsight** (Snowflake's web UI) → create a new Worksheet → paste
and run each file below, in this exact order, as `ACCOUNTADMIN`:

1. **`01_roles_and_warehouse.sql`** — creates the warehouse, database,
   schema, two roles (`OPELLA_READONLY_ROLE` for the app, `OPELLA_DBT_ROLE`
   for dbt), and two service users (`opella_svc`, `opella_dbt`).
   **Before running:** replace `REPLACE_WITH_APP_USER_PASSWORD` and
   `REPLACE_WITH_DBT_USER_PASSWORD` with real passwords.
2. **`02_create_tables.sql`** — creates the star schema (`dim_product`,
   `dim_region`, `dim_channel`, `dim_date`, `fact_sales`, `fact_inventory`)
   matching your semantic layer's metric definitions (`net_sales`,
   `gross_revenue`, `stock_on_hand`, `days_of_supply`).
3. **`03_sample_data.sql`** — populates ~2 years of synthetic sales +
   monthly inventory snapshots across 5 fictional products, 5 countries,
   4 channels, so you can test queries immediately without a real data feed.
4. **`04_verify_readonly_role.sql`** — switches to the app's actual
   `OPELLA_READONLY_ROLE` identity and confirms SELECT works while DELETE/
   CREATE are rejected by Snowflake itself (not just app-level validation).

### 1.3 Get your account identifier
```sql
SELECT CURRENT_ACCOUNT(), CURRENT_REGION();
```
Your `SNOWFLAKE_ACCOUNT` value for `.env` is typically
`<account_locator>.<region>` (e.g. `ab12345.ap-south-1`) — Snowsight also
shows this directly under **Admin → Accounts**.

### 1.4 Fill in `.env`
```
WAREHOUSE_ADAPTER=snowflake
SNOWFLAKE_ACCOUNT=ab12345.ap-south-1
SNOWFLAKE_USER=opella_svc
SNOWFLAKE_PASSWORD=<the password you set in step 1.2>
SNOWFLAKE_DATABASE=OPELLA_DW
SNOWFLAKE_SCHEMA=PUBLIC
SNOWFLAKE_WAREHOUSE=OPELLA_WH
SNOWFLAKE_ROLE=OPELLA_READONLY_ROLE
```

### 1.5 Test from Python before touching the app
```bash
python -c "
import snowflake.connector, os
conn = snowflake.connector.connect(
    account='HD60851.GCP_US_EAST4', user='opella_svc', password='harsha@123',
    database='OPELLA_DW', schema='PUBLIC', warehouse='OPELLA_WH', role='OPELLA_READONLY_ROLE'
)
cur = conn.cursor()
cur.execute('SELECT COUNT(*) FROM fact_sales')
print(cur.fetchone())
"
```
Expect a row count > 0 (several thousand, from the synthetic data).

---

## Part 2 — ServiceNow

### 2.1 Get a developer instance (free)
Go to developer.servicenow.com → sign up → **Start Building** → request a
personal developer instance (takes ~5 min to provision). You'll get:
- An instance URL: `https://devXXXXX.service-now.com`
- An admin username/password

### 2.2 Create a dedicated integration user (don't use the admin account)
In your ServiceNow instance:
1. Navigate to **User Administration → Users → New**
2. Create user `opella_integration` with a strong password
3. Go to **User Administration → Roles**, assign the `itil` role (incident
   read/write) — avoid granting `admin`.

### 2.3 Test the REST API directly (before wiring into the app)
```bash
curl -u opella_integration:PASSWORD \
  "https://devXXXXX.service-now.com/api/now/table/incident?sysparm_limit=1" \
  -H "Accept: application/json"
```
Expect a JSON response with an `result` array (possibly empty if no
incidents exist yet — that's fine).

### 2.4 Create a test incident via API (confirms write access works)
```bash
curl -u opella_integration:PASSWORD \
  -X POST "https://devXXXXX.service-now.com/api/now/table/incident" \
  -H "Content-Type: application/json" \
  -d '{"short_description": "Test incident from Opella Cockpit", "urgency": "3"}'
```
Expect a `201`-style JSON response with a generated `sys_id` and `number`
(e.g. `INC0010001`).

### 2.5 Fill in `.env`
```
SERVICENOW_ADAPTER=real
SERVICENOW_INSTANCE=https://devXXXXX.service-now.com
SERVICENOW_USERNAME=opella_integration
SERVICENOW_PASSWORD=<password>
```

### 2.6 Build the real adapter (replaces the in-memory mock)
This is new code needed in `app/tools/servicenow_tools.py` — I can generate
this as a full file (same pattern as the mock `SearchIncidentsTool`/
`CreateIncidentTool`, but calling the real Table API with `httpx`) — say
the word and I'll write it now. Keep the existing mock as a fallback when
`SERVICENOW_ADAPTER=mock` so local dev without ServiceNow access still works.

---

## Part 3 — dbt

### 3.1 Install
```bash
pip install dbt-core dbt-snowflake
```

### 3.2 Project layout
Copy the provided files into your repo:
```
dbt/
├── dbt_project.yml          ← provided
├── profiles.yml              ← provided (reads creds from env vars, not hardcoded)
└── models/
    ├── staging/
    │   ├── sources.yml       ← provided
    │   ├── stg_sales.sql     ← provided
    │   └── stg_inventory.sql ← provided
    └── marts/
        ├── int_sales_enriched.sql  ← provided
        ├── fct_sales_monthly.sql   ← provided
        └── schema.yml              ← provided (data quality tests)
```

### 3.3 Set dbt's own env vars (separate from the app's `.env`)
```bash
export SNOWFLAKE_ACCOUNT=ab12345.ap-south-1
export DBT_SNOWFLAKE_USER=opella_dbt
export DBT_SNOWFLAKE_PASSWORD=<the opella_dbt password from step 1.2>
```

### 3.4 Run it
```bash
cd dbt
dbt debug          # verifies the Snowflake connection
dbt run            # builds stg_sales, stg_inventory, int_sales_enriched, fct_sales_monthly
dbt test           # runs the not_null/unique/relationships tests from schema.yml
dbt docs generate  # produces target/manifest.json — the REAL lineage graph
```
Expect `dbt run` to report 4 models built successfully, `dbt test` to
report all tests passing (the sample data has no nulls/orphan keys by
construction).

### 3.5 Wire real lineage into the app
Replace `app/tools/dbt_tools.py` with the provided `dbt_tools_real.py` —
it reads `target/manifest.json` instead of a hardcoded dict, and honestly
reports "unavailable" if `dbt docs generate` hasn't been run yet (never
fakes lineage data).

### 3.6 Point the app's SQL generator at the dbt mart, not raw facts
Once `fct_sales_monthly` exists, update your semantic layer's `table:`
field for `net_sales`/`gross_revenue` to point at `fct_sales_monthly`
instead of the raw `fact_sales` — this gives you pre-aggregated,
tested, documented data as the query target, which is the whole point of
having dbt in the architecture (vs. just querying raw facts directly).

---

## Part 4 — End-to-End Verification

```bash
# 1. Snowflake connectivity
python -c "from app.data.snowflake_adapter import SnowflakeWarehouseAdapter; ..."

# 2. dbt build
cd dbt && dbt run && dbt test && dbt docs generate && cd ..

# 3. Backend starts cleanly
cd apps/backend && uvicorn app.main:app --reload

# 4. Full chat query hitting real Snowflake through the real pipeline
curl -N -X POST http://localhost:8000/api/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"message": "Show me net sales by product in India for 2024"}'
```
Expect real SQL in the trace output referencing `fct_sales_monthly`,
real row data back, and a chart rendering actual numbers (not the DuckDB
demo data).
