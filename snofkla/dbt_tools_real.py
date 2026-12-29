"""
Target path: apps/backend/app/tools/dbt_tools.py   (FULL REPLACEMENT)

Real dbt Lineage Tool — reads target/manifest.json produced by
`dbt docs generate`, instead of a hardcoded Python dict.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import structlog

from app.tools.base import BaseTool

logger = structlog.get_logger(__name__)


def _load_manifest() -> Optional[Dict[str, Any]]:
    from app.core.config import settings

    manifest_path = Path(getattr(settings, "DBT_PROJECT_DIR", "./dbt")) / "target" / "manifest.json"
    if not manifest_path.exists():
        logger.warning(
            "dbt_manifest_not_found",
            path=str(manifest_path),
            hint="Run `dbt docs generate` inside the dbt/ directory first.",
        )
        return None

    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


class GetModelLineageTool(BaseTool):
    """
    Returns upstream/downstream lineage for a dbt model by reading the REAL
    manifest.json (produced by `dbt docs generate`) instead of a hardcoded
    dict. Falls back to an honest "unavailable" response if dbt hasn't been
    run yet — never fakes lineage data.
    """

    name = "get_model_lineage"
    description = "Get upstream/downstream lineage and metadata for a dbt model."
    requires_approval = False
    risk_level = "low"
    target_system = "dbt"

    parameters = {
        "type": "object",
        "properties": {
            "model_name": {"type": "string", "description": "The dbt model name, e.g. 'fct_sales_monthly'"},
        },
        "required": ["model_name"],
    }

    async def execute(self, model_name: str) -> Dict[str, Any]:
        manifest = _load_manifest()
        if manifest is None:
            return {
                "status": "unavailable",
                "reason": "dbt manifest.json not found — run `dbt docs generate` in the dbt/ project first.",
                "model_name": model_name,
            }

        nodes = manifest.get("nodes", {})
        matching_key = None
        for key, node in nodes.items():
            if node.get("name") == model_name:
                matching_key = key
                break

        if matching_key is None:
            return {
                "status": "not_found",
                "model_name": model_name,
                "available_models": sorted({n.get("name") for n in nodes.values() if n.get("resource_type") == "model"}),
            }

        node = nodes[matching_key]
        depends_on_nodes = node.get("depends_on", {}).get("nodes", [])
        upstream = [nodes[n]["name"] for n in depends_on_nodes if n in nodes]

        # Downstream: find any node that depends on this one
        downstream = [
            n["name"] for n in nodes.values()
            if matching_key in n.get("depends_on", {}).get("nodes", [])
        ]

        return {
            "status": "found",
            "model_name": model_name,
            "description": node.get("description", ""),
            "database": node.get("database"),
            "schema": node.get("schema"),
            "materialization": node.get("config", {}).get("materialized"),
            "upstream_models": upstream,
            "downstream_models": downstream,
            "columns": list(node.get("columns", {}).keys()),
            "tests": [
                t["name"] for t in nodes.values()
                if t.get("resource_type") == "test" and matching_key in t.get("depends_on", {}).get("nodes", [])
            ],
        }
