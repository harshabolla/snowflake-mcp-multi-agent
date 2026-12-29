"""
Target path: apps/backend/mcp_servers/dbt_server/server.py

dbt MCP Server — reads REAL dbt artifacts from disk
=======================================================
Unlike Snowflake/ServiceNow, dbt is not a live API you connect to at
query time — it's a BUILD TOOL. You run `dbt run` / `dbt test` /
`dbt docs generate` separately (via CLI, not through this server), and
THAT process writes target/manifest.json and target/run_results.json to
disk. This server's job is narrower: read those already-generated files
and answer questions about model lineage, columns, and test results.

This server does NOT run dbt itself, does NOT need Snowflake credentials,
and does NOT do anything "live" — it's a safe, read-only inspector over
build artifacts that already exist. If those artifacts don't exist yet
(dbt hasn't been run), it honestly reports that instead of fabricating
lineage data — matching the "never fake external integrations" principle
from your architecture doc.

Exposes:
  - get_model_lineage(model_name)   -> upstream/downstream + metadata
  - list_models()                    -> all models currently in the manifest
  - get_test_results(model_name)     -> pass/fail status from last `dbt test`
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from mcp.server.mcpserver import MCPServer

mcp_server = MCPServer("dbt-mcp-server")


def _dbt_project_dir() -> Path:
    # Passed in via env var by the client (mirrors how Snowflake/ServiceNow
    # credentials are passed) — defaults to "./dbt" relative to cwd if unset.
    return Path(os.environ.get("DBT_PROJECT_DIR", "./dbt"))


def _load_manifest() -> Optional[Dict[str, Any]]:
    manifest_path = _dbt_project_dir() / "target" / "manifest.json"
    if not manifest_path.exists():
        return None
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _load_run_results() -> Optional[Dict[str, Any]]:
    run_results_path = _dbt_project_dir() / "target" / "run_results.json"
    if not run_results_path.exists():
        return None
    with open(run_results_path, "r", encoding="utf-8") as f:
        return json.load(f)


@mcp_server.tool()
def get_model_lineage(model_name: str) -> str:
    """Get upstream/downstream lineage and metadata for a dbt model, read
    from the REAL target/manifest.json produced by `dbt docs generate`."""
    manifest = _load_manifest()
    if manifest is None:
        return json.dumps({
            "status": "unavailable",
            "reason": "dbt manifest.json not found — run `dbt docs generate` "
                      "in the dbt project directory first.",
            "model_name": model_name,
        })

    nodes = manifest.get("nodes", {})
    matching_key = next((k for k, n in nodes.items() if n.get("name") == model_name), None)

    if matching_key is None:
        available = sorted({n.get("name") for n in nodes.values() if n.get("resource_type") == "model"})
        return json.dumps({"status": "not_found", "model_name": model_name, "available_models": available})

    node = nodes[matching_key]
    depends_on = node.get("depends_on", {}).get("nodes", [])
    upstream = [nodes[n]["name"] for n in depends_on if n in nodes]
    downstream = [n["name"] for n in nodes.values() if matching_key in n.get("depends_on", {}).get("nodes", [])]

    return json.dumps({
        "status": "found",
        "model_name": model_name,
        "description": node.get("description", ""),
        "database": node.get("database"),
        "schema": node.get("schema"),
        "materialization": node.get("config", {}).get("materialized"),
        "upstream_models": upstream,
        "downstream_models": downstream,
        "columns": list(node.get("columns", {}).keys()),
    })


@mcp_server.tool()
def list_models() -> str:
    """List all models currently present in the dbt manifest."""
    manifest = _load_manifest()
    if manifest is None:
        return json.dumps({
            "status": "unavailable",
            "reason": "dbt manifest.json not found — run `dbt docs generate` first.",
            "models": [],
        })

    nodes = manifest.get("nodes", {})
    models = [
        {"name": n.get("name"), "schema": n.get("schema"), "materialization": n.get("config", {}).get("materialized")}
        for n in nodes.values() if n.get("resource_type") == "model"
    ]
    return json.dumps({"status": "found", "count": len(models), "models": models})


@mcp_server.tool()
def get_test_results(model_name: str) -> str:
    """Get pass/fail test results for a model from the last `dbt test` run
    (reads target/run_results.json)."""
    run_results = _load_run_results()
    if run_results is None:
        return json.dumps({
            "status": "unavailable",
            "reason": "run_results.json not found — run `dbt test` first.",
            "model_name": model_name,
        })

    manifest = _load_manifest()
    nodes = manifest.get("nodes", {}) if manifest else {}

    relevant_results = []
    for result in run_results.get("results", []):
        unique_id = result.get("unique_id", "")
        node = nodes.get(unique_id, {})
        depends_on = node.get("depends_on", {}).get("nodes", [])
        model_key = next((k for k, n in nodes.items() if n.get("name") == model_name), None)

        if unique_id.startswith("test.") and model_key in depends_on:
            relevant_results.append({
                "test_name": node.get("name", unique_id),
                "status": result.get("status"),
                "message": result.get("message", ""),
            })

    return json.dumps({
        "status": "found",
        "model_name": model_name,
        "test_count": len(relevant_results),
        "tests": relevant_results,
    })


if __name__ == "__main__":
    mcp_server.run(transport="stdio")
