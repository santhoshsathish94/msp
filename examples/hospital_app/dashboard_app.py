"""End-to-End Real App Built Strictly Over MSP (0 Direct DB/File Access).

This exact unmodified app runs in two modes:
- DEV mode  : Builds & verifies panels using ONLY `structure/describe` + `structure/sample_synthetic` (0 real rows).
- PROD mode : Runs the exact same plans against live real data + on-prem GPU Vision model -> Human-UI sink (0 B to AI).
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any, Dict, List


class MSPAnalyticsApp:
    """Zero-Data client app that orchestrates structured + multimodal local pipelines."""

    def __init__(self, msp_url: str, bearer_token: str) -> None:
        self.msp_url = msp_url
        self.bearer_token = bearer_token

    def rpc(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": {"_meta": {"mspVersion": "0.2.1", "egressPolicy": "ZERO_DATA"}, **params},
        }
        req = urllib.request.Request(
            self.msp_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.bearer_token}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def verify_on_synthetic_mirror(self, source_id: str) -> Dict[str, Any]:
        """DEV Phase: Fetch Structure IR + 100% synthetic fixture (0 real rows)."""
        ir = self.rpc("structure/describe", {"sourceId": source_id})["result"]
        synth = self.rpc("structure/sample_synthetic", {"sourceId": source_id, "rowsPerEntity": 10})["result"]
        assert synth["syntheticOnly"] is True and synth["dataEgressBytes"] == 0
        return {"ir": ir, "synthetic": synth}

    def run_production_dashboard(
        self,
        india_source_id: str,
        tn_source_id: str,
        radiology_source_id: str,
        local_vlm_url: str,
        consent_token: str,
    ) -> List[Dict[str, Any]]:
        """PROD Phase: Execute all 3 real panels locally -> Human-UI HTML sink (0 B egress)."""
        panels: List[Dict[str, Any]] = []

        # Panel 1: Real Pan-India 58-City Expansion Analytics (msp_ast_v1)
        p1 = self.rpc(
            "plan/execute_local",
            {
                "sourceId": india_source_id,
                "title": "Panel 1: Top Underserved North & NE Hospital Hubs",
                "plan": {
                    "entity": "india_cities",
                    "where": [{"field": "region", "op": "in", "value": ["North-East", "North (UP)", "North (Punjab)"]}],
                    "select": [
                        {"field": "city", "as": "city"},
                        {"field": "region", "as": "region"},
                        {"field": "pop_15km", "as": "pop_15km"},
                        {"field": "osm_hospitals_15km", "as": "osm_hospitals_15km"},
                        {"field": "overall_regional", "as": "overall_regional"},
                    ],
                    "order_by": {"field": "overall_regional", "dir": "desc"},
                    "limit": 10,
                },
            },
        )["result"]
        panels.append(p1)

        # Panel 2: Real Tamil Nadu Postgres District Paying Power vs Private Hospitals (sql_readonly)
        p2 = self.rpc(
            "plan/execute_local",
            {
                "sourceId": tn_source_id,
                "title": "Panel 2: TN District Paying Power vs Private Hospitals",
                "query": """
                SELECT d.district_name AS district_name,
                       d.total_population AS total_population,
                       COUNT(h.hospital_id) AS pvt_hospitals,
                       ROUND(MAX(e.spend_per_user_inr), 0) AS spend_per_user_inr
                FROM districts d
                JOIN hospitals h ON h.district_id = d.district_id
                JOIN district_economics_quarterly e ON e.district_id = d.district_id
                WHERE h.is_official = true AND h.ownership = 'private'
                  AND e.year = 2026 AND e.quarter = 3
                GROUP BY d.district_name, d.total_population
                ORDER BY spend_per_user_inr DESC
                LIMIT 10
                """,
            },
        )["result"]
        panels.append(p2)

        # Panel 3: On-Prem GPU Vision Triage on Real PNG Scan Files (DPDP consent-gated)
        p3 = self.rpc(
            "local_vlm/execute",
            {
                "sourceId": radiology_source_id,
                "entity": "ImagingStudy",
                "imageField": "scanPath",
                "groupField": "department",
                "localVlmUrl": local_vlm_url,
                "localVlmModel": "qwen2.5-vl-local",
                "consentToken": consent_token,
                "title": "Panel 3: On-Prem GPU Radiology Scan Triage",
            },
        )["result"]
        panels.append(p3)

        return panels
