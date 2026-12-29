"""REST / JSON API & JSONL/Parquet Universal Adapters (`msp_ast_v1`).

Proves MSP works identically over internal HTTP REST APIs (ERP/CRM/Billing)
and columnar/line-delimited files (JSONL / Parquet) with zero SQL.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..ast_engine import execute_ast_local, verify_ast_plan
from ..egress_gate import bucket_row_count, validate_egress
from ..local_ai_operator import assert_local_only_url


class RESTJsonAdapter:
    """Adapter for internal HTTP REST JSON collection endpoints (loopback/private LAN only)."""

    def __init__(
        self,
        source_id: str,
        entity_name: str,
        endpoint_url: str,
        field_defs: List[Dict[str, Any]],
        results_dir: Path,
        capabilities: Optional[Dict[str, bool]] = None,
    ) -> None:
        self.source_id = source_id
        self.entity_name = entity_name
        self.endpoint_url = assert_local_only_url(endpoint_url)
        self.field_defs = field_defs
        self.results_dir = results_dir
        self.entity_caps = capabilities or {"filterable": True, "sortable": True}

    def _fetch_records(self) -> List[Dict[str, Any]]:
        with urllib.request.urlopen(self.endpoint_url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, list) else data.get("items", [])

    def describe_structure(self) -> Dict[str, Any]:
        return {
            "mspVersion": "0.2.1",
            "sourceId": self.source_id,
            "sourceKind": "rest_json_api",
            "dialect": "msp_ast_v1",
            "entities": [
                {
                    "name": self.entity_name,
                    "kind": "rest_endpoint",
                    "description": f"Internal REST collection ({self.entity_name})",
                    "rowCountBucket": "10-100",
                    "capabilities": self.entity_caps,
                    "fields": self.field_defs,
                }
            ],
            "relations": [],
            "capabilities": {
                "planLanguages": ["msp_ast_v1"],
                "operators": ["filter", "aggregate", "sort", "limit"],
                "renderTargets": ["local_html"],
                "extensions": [],
                "localAiOperators": [],
            },
        }

    def verify_plan(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        vr = verify_ast_plan(plan, self.describe_structure())
        return validate_egress(
            "plan/verify",
            {
                "valid": vr.valid,
                "errorCode": vr.error_code,
                "policyReason": vr.policy_reason,
                "checkedEntities": vr.checked_entities,
                "outputSchema": vr.output_schema if vr.valid else [],
                "dataEgressBytes": 0,
            },
        )

    def execute_local(self, plan: Dict[str, Any], title: str = "MSP REST API Result") -> Dict[str, Any]:
        records = self._fetch_records()
        return execute_ast_local(plan, self.describe_structure(), {self.entity_name: records}, self.results_dir, title=title)


class ColumnarFileAdapter:
    """Adapter for local JSONL (and Parquet when pyarrow is installed) using `msp_ast_v1`."""

    def __init__(
        self,
        source_id: str,
        entity_name: str,
        file_path: Path,
        field_defs: List[Dict[str, Any]],
        results_dir: Path,
    ) -> None:
        self.source_id = source_id
        self.entity_name = entity_name
        self.file_path = file_path
        self.field_defs = field_defs
        self.results_dir = results_dir
        self._records = self._load_file()

    def _load_file(self) -> List[Dict[str, Any]]:
        if self.file_path.suffix.lower() == ".parquet":
            import pyarrow.parquet as pq  # optional dependency

            return pq.read_table(self.file_path).to_pylist()
        rows: List[Dict[str, Any]] = []
        with self.file_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows

    def describe_structure(self) -> Dict[str, Any]:
        return {
            "mspVersion": "0.2.1",
            "sourceId": self.source_id,
            "sourceKind": "parquet" if self.file_path.suffix.lower() == ".parquet" else "jsonl_file",
            "dialect": "msp_ast_v1",
            "entities": [
                {
                    "name": self.entity_name,
                    "kind": "columnar_file",
                    "description": f"Local file '{self.file_path.name}'",
                    "rowCountBucket": bucket_row_count(len(self._records)),
                    "capabilities": {"filterable": True, "sortable": True},
                    "fields": self.field_defs,
                }
            ],
            "relations": [],
            "capabilities": {
                "planLanguages": ["msp_ast_v1"],
                "operators": ["filter", "aggregate", "sort", "limit"],
                "renderTargets": ["local_html"],
                "extensions": [],
                "localAiOperators": [],
            },
        }

    def verify_plan(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        vr = verify_ast_plan(plan, self.describe_structure())
        return validate_egress(
            "plan/verify",
            {
                "valid": vr.valid,
                "errorCode": vr.error_code,
                "policyReason": vr.policy_reason,
                "checkedEntities": vr.checked_entities,
                "outputSchema": vr.output_schema if vr.valid else [],
                "dataEgressBytes": 0,
            },
        )

    def execute_local(self, plan: Dict[str, Any], title: str = "MSP File Analytics") -> Dict[str, Any]:
        return execute_ast_local(plan, self.describe_structure(), {self.entity_name: self._records}, self.results_dir, title=title)
