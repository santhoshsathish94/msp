"""Tabular CSV / Flat-File Adapter using MSP's Universal `msp_ast_v1` Engine.

Proves the exact same `msp_ast_v1` JSON plan language works seamlessly on flat
tabular files (CSV/Parquet/JSONL) with zero SQL required.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Any, Dict, List

from ..ast_engine import execute_ast_local, verify_ast_plan
from ..egress_gate import bucket_row_count, validate_egress


class TabularCSVAdapter:
    def __init__(
        self,
        source_id: str,
        entity_name: str,
        csv_path: Path,
        field_defs: List[Dict[str, Any]],
        results_dir: Path,
    ) -> None:
        self.source_id = source_id
        self.entity_name = entity_name
        self.csv_path = csv_path
        self.field_defs = field_defs
        self.results_dir = results_dir
        self._records = self._load_csv()

    def _load_csv(self) -> List[Dict[str, Any]]:
        type_map = {f["name"]: f.get("type", "utf8") for f in self.field_defs}
        rows: List[Dict[str, Any]] = []
        with self.csv_path.open("r", encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                typed: Dict[str, Any] = {}
                for k, v in r.items():
                    t = type_map.get(k, "utf8")
                    if v == "" or v is None:
                        typed[k] = None
                    elif t == "int64":
                        typed[k] = int(v)
                    elif t in ("float64", "decimal"):
                        typed[k] = float(v)
                    else:
                        typed[k] = v
                rows.append(typed)
        return rows

    def describe_structure(self) -> Dict[str, Any]:
        today = date.today().isoformat()
        enriched = []
        for f in self.field_defs:
            fc = dict(f)
            if fc.get("sensitivity") == "public_meta" and fc.get("profileEnum"):
                counts: Dict[str, int] = {}
                for r in self._records:
                    val = r.get(fc["name"])
                    if val is not None:
                        counts[str(val)] = counts.get(str(val), 0) + 1
                vals = [k for k, c in sorted(counts.items(), key=lambda x: -x[1]) if c >= 2]
                fc["safeProfile"] = {
                    "kind": "k_anonymous_enum",
                    "kThreshold": 2,
                    "snapshotDate": today,
                    "values": vals[:50],
                }
            enriched.append(fc)
        return {
            "mspVersion": "0.2.1",
            "sourceId": self.source_id,
            "sourceKind": "tabular_csv",
            "dialect": "msp_ast_v1",
            "entities": [
                {
                    "name": self.entity_name,
                    "kind": "file_table",
                    "description": f"Local CSV file '{self.csv_path.name}'",
                    "rowCountBucket": bucket_row_count(len(self._records)),
                    "capabilities": {"filterable": True, "sortable": True},
                    "fields": enriched,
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

    def execute_local(self, plan: Dict[str, Any], title: str = "MSP CSV Analytics") -> Dict[str, Any]:
        return execute_ast_local(
            plan,
            self.describe_structure(),
            {self.entity_name: self._records},
            self.results_dir,
            title=title,
        )
