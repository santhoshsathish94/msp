"""MSP v0.2.1 Cycle 3 Test Suite — FHIR Cross-Entity Joins, MCP 2.0 Tasks,
MRTR URL-Mode Elicitation, OAuth 2.1 Bearer Hook, & Hybrid Local On-Prem AI Operator.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from msp_core.adapters.fhir_hospital import FHIRHospitalAdapter
from msp_core.http_server import MSPRouter, start_http_server


def rpc(url: str, method: str, params: dict | None = None, token: str | None = None) -> dict:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {"_meta": {"mspVersion": "0.2.1", "egressPolicy": "ZERO_DATA"}, **(params or {})},
    }
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    results_dir = ROOT / "local_results"
    fhir = FHIRHospitalAdapter(results_dir=results_dir)
    valid_token = "msp_demo_oauth21_rfc8707_token"
    router = MSPRouter(
        adapters={"hospital_fhir_r4": fhir},
        results_dir=results_dir,
        token_validator=lambda t: t == valid_token,
    )
    httpd = start_http_server(router, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/msp"

    try:
        # 1. OAuth 2.1 + RFC 8707 Bearer enforcement (401 + WWW-Authenticate when missing)
        try:
            rpc(url, "server/discover")
            raise AssertionError("Expected HTTP 401 without Bearer token!")
        except urllib.error.HTTPError as e:
            assert e.code == 401 and "resource_metadata" in (e.headers.get("WWW-Authenticate") or "")
        print("1. OAuth 2.1 + RFC 8707 Bearer guard verified (401 + WWW-Authenticate).")

        # 2. Cross-entity FHIR join: Encounter JOIN Patient -> Patient.gender (public_meta) ALLOWED
        join_ok = rpc(
            url,
            "plan/execute_local",
            {
                "sourceId": "hospital_fhir_r4",
                "title": "FHIR Encounter x Patient — Avg Bill by Gender & Department",
                "plan": {
                    "entity": "Encounter",
                    "join": {"entity": "Patient", "on": {"left": "subjectId", "right": "id"}},
                    "group_by": ["Patient.gender", "serviceType.text"],
                    "select": [
                        {"field": "Patient.gender", "as": "gender"},
                        {"field": "serviceType.text", "as": "department"},
                    ],
                    "aggregates": [
                        {"fn": "count", "as": "cases"},
                        {"fn": "avg", "as": "avg_bill_inr", "field": "billedAmountInr"},
                    ],
                    "order_by": {"field": "cases", "dir": "desc"},
                    "limit": 10,
                },
            },
            token=valid_token,
        )["result"]
        assert join_ok["status"] == "ok" and join_ok["dataEgressBytes"] == 0
        print("2. Cross-entity FHIR join (Encounter <-> Patient.gender) passed:", join_ok["rowCountBucket"], "0 B egress")

        # 3. Cross-entity FHIR join attempting to sneak out Patient.name.family (pii_direct) -> BLOCKED!
        join_pii = rpc(
            url,
            "plan/verify",
            {
                "sourceId": "hospital_fhir_r4",
                "plan": {
                    "entity": "Encounter",
                    "join": {"entity": "Patient", "on": {"left": "subjectId", "right": "id"}},
                    "select": [{"field": "Patient.name.family", "as": "surname"}],
                    "limit": 5,
                },
            },
            token=valid_token,
        )["result"]
        assert not join_pii["valid"] and join_pii["errorCode"] == "CONSENT_REQUIRED" and join_pii["policyReason"] == "RESTRICTED_FIELD"
        print("3. Cross-entity join PII exfil (Patient.name.family) blocked:", join_pii["errorCode"], join_pii["policyReason"])

        # 4. Async MCP 2.0 Tasks extension (`async: true` -> `tasks/status` -> Zero-Data Receipt)
        t_init = rpc(
            url,
            "plan/execute_local",
            {
                "sourceId": "hospital_fhir_r4",
                "async": True,
                "title": "Async Hospital Department Summary",
                "plan": {
                    "entity": "Encounter",
                    "group_by": ["serviceType.text"],
                    "select": [{"field": "serviceType.text", "as": "department"}],
                    "aggregates": [{"fn": "count", "as": "cases"}],
                    "limit": 10,
                },
            },
            token=valid_token,
        )["result"]
        tid = t_init["taskId"]
        assert tid.startswith("task_") and t_init["dataEgressBytes"] == 0
        final_st = None
        for _ in range(30):
            st = rpc(url, "tasks/status", {"taskId": tid}, token=valid_token)["result"]
            if st["state"] == "completed":
                final_st = st
                break
            time.sleep(0.05)
        assert final_st is not None and final_st["receipt"]["status"] == "ok" and final_st["dataEgressBytes"] == 0
        print("4. MCP 2.0 Async Tasks extension verified:", tid, final_st["state"], "0 B egress")

        # 5. MRTR URL-Mode Elicitation -> Out-of-Band DPDP Consent -> On-Prem Local AI Operator on PHI clinicalNote
        elicit = rpc(
            url,
            "local_ai/execute",
            {
                "sourceId": "hospital_fhir_r4",
                "entity": "Encounter",
                "textField": "clinicalNote",
                "groupField": "serviceType.text",
                "title": "On-Prem Clinical Note Tagger",
            },
            token=valid_token,
        )["result"]
        assert elicit["status"] == "input_required" and elicit["elicitationMode"] == "url" and elicit["dataEgressBytes"] == 0
        consent_token = elicit["consentUrl"].split("/")[-1]
        print("5. MRTR URL-Mode Elicitation triggered for PHI clinicalNote:", elicit["consentUrl"])

        # Human approves DPDP consent out-of-band inside hospital boundary
        router.approve_consent_locally(consent_token, "dpdp_phi_local_only")

        local_ai_ok = rpc(
            url,
            "local_ai/execute",
            {
                "sourceId": "hospital_fhir_r4",
                "entity": "Encounter",
                "textField": "clinicalNote",
                "groupField": "serviceType.text",
                "consentToken": consent_token,
                "title": "On-Prem Clinical Note Tagger (Consented)",
            },
            token=valid_token,
        )["result"]
        assert local_ai_ok["status"] == "ok" and local_ai_ok["dataEgressBytes"] == 0
        hreq = urllib.request.Request(
            f"http://127.0.0.1:{port}/results/{local_ai_ok['runId']}",
            headers={"Authorization": f"Bearer {valid_token}"},
        )
        with urllib.request.urlopen(hreq, timeout=5) as hresp:
            body = hresp.read().decode("utf-8")
            assert "Hypertension" in body and "PHI Never Left Firewall" in body
        print("6. Hybrid On-Prem Local AI Operator executed on PHI -> Human-UI sink (0 B to Frontier AI)!\n")

        print("ALL 6 CYCLE-3 MSP TESTS PASSED (Joins + OAuth 2.1 + Async Tasks + MRTR Elicitation + Local AI)!")
        return 0
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
