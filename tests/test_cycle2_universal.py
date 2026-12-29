"""MSP v0.2.1 Cycle 2 (N=10) Universal Multi-Domain & MCP 2.0 HTTP Test Suite.

Validates:
- Adapter 1: PostgreSQL (tn_analytics) — aliased int64 typing + policyReason enum
- Adapter 2: HL7 FHIR R4 Nested Hospital EHR — per-leaf PII/PHI blocking vs public_meta analytics
- Adapter 3: Tabular CSV File — same portable `msp_ast_v1` plan language, zero SQL
- Transport: Stateless Streamable HTTP JSON-RPC 2.0 (`POST /msp` + MCP 2.0 `tools/call` + `GET /results/<run>`)
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from msp_core.adapters.fhir_hospital import FHIRHospitalAdapter
from msp_core.adapters.tabular_csv import TabularCSVAdapter
from msp_core.http_server import MSPRouter, start_http_server
from msp_core.server import MSPServer


def rpc(url: str, method: str, params: dict | None = None) -> dict:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {"_meta": {"mspVersion": "0.2.1", "egressPolicy": "ZERO_DATA"}, **(params or {})},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    results_dir = ROOT / "local_results"
    results_dir.mkdir(parents=True, exist_ok=True)

    # Create a tiny synthetic pharmacy CSV locally for Adapter 3
    csv_path = results_dir / "synthetic_pharmacy.csv"
    csv_path.write_text(
        "sku_id,category,branch_city,stock_units,unit_price_inr,supplier_contact\n"
        "RX01,Cardiology,Chennai,420,180,vendorA@example.com\n"
        "RX02,Cardiology,Coimbatore,190,180,vendorA@example.com\n"
        "RX03,Antibiotics,Chennai,850,45,vendorB@example.com\n"
        "RX04,Antibiotics,Madurai,610,45,vendorB@example.com\n"
        "RX05,Oncology,Chennai,95,2400,vendorC@example.com\n"
        "RX06,Oncology,Coimbatore,60,2400,vendorC@example.com\n",
        encoding="utf-8",
    )

    dsn = os.environ.get("MSP_TEST_DSN", "host=127.0.0.1 dbname=tn_analytics user=msp_reader password=msp_local_readonly_dev")
    pg_adapter = MSPServer(
        policy_path=ROOT / "examples/tn_analytics/policy.yaml",
        db_dsn=dsn,
        skill_path=ROOT / "examples/tn_analytics/SKILL.md",
        results_dir=results_dir,
    )
    fhir_adapter = FHIRHospitalAdapter(results_dir=results_dir)
    csv_adapter = TabularCSVAdapter(
        source_id="pharmacy_csv",
        entity_name="pharmacy_inventory",
        csv_path=csv_path,
        field_defs=[
            {"name": "sku_id", "type": "utf8", "sensitivity": "internal_id"},
            {"name": "category", "type": "utf8", "sensitivity": "public_meta", "profileEnum": True},
            {"name": "branch_city", "type": "utf8", "sensitivity": "public_meta", "profileEnum": True},
            {"name": "stock_units", "type": "int64", "sensitivity": "internal_metric"},
            {"name": "unit_price_inr", "type": "float64", "sensitivity": "internal_metric"},
            {"name": "supplier_contact", "type": "utf8", "sensitivity": "pii_direct"},
        ],
        results_dir=results_dir,
    )

    router = MSPRouter(
        adapters={
            "tn_analytics_pg": pg_adapter,
            "hospital_fhir_r4": fhir_adapter,
            "pharmacy_csv": csv_adapter,
        },
        results_dir=results_dir,
    )
    httpd = start_http_server(router, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{port}/msp"

    try:
        # 1. Stateless server/discover & structure/list across 3 paradigms
        disc = rpc(url, "server/discover")["result"]
        assert disc["egressPolicy"] == "ZERO_DATA" and len(disc["sources"]) == 3
        slist = rpc(url, "structure/list")["result"]
        print("1. Discovered 3 universal sources:", [s["sourceId"] + ":" + s["sourceKind"] for s in slist["sources"]])

        # 2. Postgres fix check: aliased int64 type + safe policyReason enum
        pg_ok = rpc(
            url,
            "plan/execute_local",
            {
                "sourceId": "tn_analytics_pg",
                "title": "Top 5 Districts by Population",
                "query": "SELECT d.district_name AS district_name, d.total_population AS total_population FROM districts d ORDER BY total_population DESC LIMIT 5",
            },
        )["result"]
        types = {c["name"]: c["type"] for c in pg_ok["outputSchema"]}
        assert types["total_population"] == "int64", f"Expected int64, got {types}"
        print("2. Postgres aliased int64 fix verified:", pg_ok["outputSchema"])

        pg_deny = rpc(
            url,
            "plan/verify",
            {"sourceId": "tn_analytics_pg", "query": "SELECT * FROM districts LIMIT 5"},
        )["result"]
        assert pg_deny["errorCode"] == "POLICY_DENIED" and pg_deny["policyReason"] == "SELECT_STAR"
        print("3. Safe fixed-enum policyReason verified:", pg_deny["errorCode"], pg_deny["policyReason"])

        # 4. HL7 FHIR R4 Hospital EHR — public_meta leaf `address.city` ALLOWED (0 B egress)
        fhir_city = rpc(
            url,
            "plan/execute_local",
            {
                "sourceId": "hospital_fhir_r4",
                "title": "Hospital Patients by City (FHIR R4)",
                "plan": {
                    "entity": "Patient",
                    "group_by": ["address.city"],
                    "select": [{"field": "address.city", "as": "city"}],
                    "aggregates": [{"fn": "count", "as": "patient_count"}],
                    "order_by": {"field": "patient_count", "dir": "desc"},
                    "limit": 10,
                },
            },
        )["result"]
        assert fhir_city["status"] == "ok" and fhir_city["dataEgressBytes"] == 0
        print("4. FHIR Patient.address.city (public_meta) executed locally:", fhir_city["rowCountBucket"], "0 B egress")

        # 5. HL7 FHIR R4 — nested PII leaf `address.line` BLOCKED (CONSENT_REQUIRED)
        fhir_pii = rpc(
            url,
            "plan/verify",
            {
                "sourceId": "hospital_fhir_r4",
                "plan": {
                    "entity": "Patient",
                    "where": [{"field": "address.line", "op": "eq", "value": "10 Synthetic Street"}],
                    "select": [{"field": "address.city", "as": "city"}],
                    "limit": 10,
                },
            },
        )["result"]
        assert not fhir_pii["valid"] and fhir_pii["errorCode"] == "CONSENT_REQUIRED" and fhir_pii["policyReason"] == "RESTRICTED_FIELD"
        print("5. FHIR nested PII leaf (Patient.address.line) blocked:", fhir_pii["errorCode"], fhir_pii["policyReason"])

        # 6. HL7 FHIR R4 — Encounter department analytics (public_meta + internal_metric)
        fhir_enc = rpc(
            url,
            "plan/execute_local",
            {
                "sourceId": "hospital_fhir_r4",
                "title": "IPD Encounters — Avg LOS & Billed Amount by Department",
                "plan": {
                    "entity": "Encounter",
                    "where": [{"field": "class.code", "op": "eq", "value": "IPD"}],
                    "group_by": ["serviceType.text"],
                    "select": [{"field": "serviceType.text", "as": "department"}],
                    "aggregates": [
                        {"fn": "count", "as": "ipd_cases"},
                        {"fn": "avg", "as": "avg_los_days", "field": "lengthOfStayDays"},
                        {"fn": "avg", "as": "avg_bill_inr", "field": "billedAmountInr"},
                    ],
                    "order_by": {"field": "avg_bill_inr", "dir": "desc"},
                    "limit": 10,
                },
            },
        )["result"]
        assert fhir_enc["status"] == "ok" and fhir_enc["dataEgressBytes"] == 0
        print("6. FHIR IPD Encounter department analytics executed locally:", fhir_enc["outputSchema"])

        # 7. HL7 FHIR R4 — clinicalNote (`phi_clinical`) BLOCKED
        fhir_phi = rpc(
            url,
            "plan/verify",
            {
                "sourceId": "hospital_fhir_r4",
                "plan": {"entity": "Encounter", "select": [{"field": "clinicalNote", "as": "note"}], "limit": 5},
            },
        )["result"]
        assert not fhir_phi["valid"] and fhir_phi["errorCode"] == "CONSENT_REQUIRED"
        print("7. FHIR PHI clinicalNote blocked:", fhir_phi["errorCode"])

        # 8. Tabular CSV — EXACT same `msp_ast_v1` plan language, zero SQL!
        csv_ok = rpc(
            url,
            "plan/execute_local",
            {
                "sourceId": "pharmacy_csv",
                "title": "Pharmacy Stock Units by Category",
                "plan": {
                    "entity": "pharmacy_inventory",
                    "group_by": ["category"],
                    "select": [{"field": "category", "as": "category"}],
                    "aggregates": [{"fn": "sum", "as": "total_units", "field": "stock_units"}],
                    "order_by": {"field": "total_units", "dir": "desc"},
                    "limit": 10,
                },
            },
        )["result"]
        assert csv_ok["status"] == "ok" and csv_ok["dataEgressBytes"] == 0
        print("8. CSV universal msp_ast_v1 executed locally:", csv_ok["rowCountBucket"], "0 B egress")

        # 9. MCP 2.0 dual-bound `tools/call` + `structuredContent`
        mcp_call = rpc(
            url,
            "tools/call",
            {
                "name": "msp_plan_verify",
                "arguments": {
                    "sourceId": "pharmacy_csv",
                    "plan": {"entity": "pharmacy_inventory", "select": [{"field": "supplier_contact", "as": "c"}], "limit": 5},
                },
            },
        )["result"]["structuredContent"]
        assert not mcp_call["valid"] and mcp_call["errorCode"] == "CONSENT_REQUIRED"
        print("9. MCP 2.0 tools/call dual-binding verified (supplier_contact PII blocked):", mcp_call["errorCode"])

        # 10. Local Human-UI HTML sink serves real result directly over localhost
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/results/{fhir_enc['runId']}", timeout=5) as hresp:
            html_body = hresp.read().decode("utf-8")
            assert hresp.status == 200 and "Cardiology" in html_body and "0 B sent to AI" in html_body
        print("10. Local Human-UI HTML sink verified on localhost (real rows visible to human, 0 B to AI).\n")

        print("ALL 10 CYCLE-2 UNIVERSAL MSP TESTS PASSED (Postgres + HL7 FHIR R4 + CSV + MCP 2.0 HTTP)!")
        return 0
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
