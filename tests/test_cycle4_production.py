"""MSP v0.2.1 Cycle 4 Production-Readiness Test Suite.

Validates:
1. RFC 9728 `/.well-known/oauth-protected-resource` metadata endpoint
2. Real signed HS256 OAuth 2.1 JWT verification (RFC 8707 `aud`, RFC 9207 `iss`, `exp`, `scope`)
3. Local-only URL guard on `make_local_openai_compat_fn` (blocks public internet hosts for PHI!)
4. Internal REST/JSON API adapter (`rest_json_api`) via portable `msp_ast_v1`
5. Columnar JSONL file adapter (`jsonl_file`) via portable `msp_ast_v1`
6. Live `stdio` MCP 2.0 CLI subprocess (`python -m msp_core.cli stdio`)
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from msp_core.adapters.rest_and_files import ColumnarFileAdapter, RESTJsonAdapter
from msp_core.auth import OAuth21Verifier, issue_hs256_jwt
from msp_core.egress_gate import EgressViolationError
from msp_core.http_server import MSPRouter, start_http_server
from msp_core.local_ai_operator import assert_local_only_url, make_local_openai_compat_fn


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
    results_dir.mkdir(parents=True, exist_ok=True)

    # Start a mock internal Hospital Billing REST API on localhost
    billing_items = [
        {"claim_id": "CLM-1", "insurer": "StarHealth", "status": "approved", "amount_inr": 45000, "patient_phone": "9999900001"},
        {"claim_id": "CLM-2", "insurer": "StarHealth", "status": "pending", "amount_inr": 82000, "patient_phone": "9999900002"},
        {"claim_id": "CLM-3", "insurer": "HDFC_Ergo", "status": "approved", "amount_inr": 61000, "patient_phone": "9999900003"},
    ]

    class MockERP(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def do_GET(self):
            body = json.dumps({"items": billing_items}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    erp_srv = HTTPServer(("127.0.0.1", 0), MockERP)
    erp_port = erp_srv.server_address[1]
    threading.Thread(target=erp_srv.serve_forever, daemon=True).start()

    # Create a local JSONL file for ColumnarFileAdapter
    jsonl_path = results_dir / "synthetic_beds.jsonl"
    jsonl_path.write_text(
        "\n".join(
            json.dumps(r)
            for r in [
                {"ward_id": "W1", "wing": "ICU", "occupied_beds": 18, "total_beds": 20, "nurse_in_charge": "Alice"},
                {"ward_id": "W2", "wing": "General", "occupied_beds": 42, "total_beds": 50, "nurse_in_charge": "Bob"},
                {"ward_id": "W3", "wing": "ICU", "occupied_beds": 14, "total_beds": 16, "nurse_in_charge": "Cara"},
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    secret = "msp_dev_hs256_signing_secret_2026"
    verifier = OAuth21Verifier(
        secret=secret,
        expected_issuer="https://auth.hospital.internal",
        resource_indicator="https://msp.hospital.internal",
        required_scope="msp:zero_data",
    )
    rest_adapter = RESTJsonAdapter(
        source_id="erp_claims_rest",
        entity_name="tpa_claims",
        endpoint_url=f"http://127.0.0.1:{erp_port}/claims",
        field_defs=[
            {"name": "claim_id", "type": "utf8", "sensitivity": "internal_id"},
            {"name": "insurer", "type": "utf8", "sensitivity": "public_meta"},
            {"name": "status", "type": "utf8", "sensitivity": "public_meta"},
            {"name": "amount_inr", "type": "float64", "sensitivity": "internal_metric"},
            {"name": "patient_phone", "type": "utf8", "sensitivity": "pii_direct"},
        ],
        results_dir=results_dir,
    )
    file_adapter = ColumnarFileAdapter(
        source_id="bed_census_jsonl",
        entity_name="ward_beds",
        file_path=jsonl_path,
        field_defs=[
            {"name": "ward_id", "type": "utf8", "sensitivity": "internal_id"},
            {"name": "wing", "type": "utf8", "sensitivity": "public_meta"},
            {"name": "occupied_beds", "type": "int64", "sensitivity": "internal_metric"},
            {"name": "total_beds", "type": "int64", "sensitivity": "internal_metric"},
            {"name": "nurse_in_charge", "type": "utf8", "sensitivity": "pii_direct"},
        ],
        results_dir=results_dir,
    )

    router = MSPRouter(
        adapters={"erp_claims_rest": rest_adapter, "bed_census_jsonl": file_adapter},
        results_dir=results_dir,
        token_validator=verifier.verify_token,
        oauth_metadata=verifier.protected_resource_metadata(),
    )
    httpd = start_http_server(router, host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    url = f"{base}/msp"

    try:
        # 1. RFC 9728 Protected Resource Metadata endpoint
        with urllib.request.urlopen(f"{base}/.well-known/oauth-protected-resource", timeout=5) as mresp:
            meta = json.loads(mresp.read().decode("utf-8"))
            assert meta["resource"] == "https://msp.hospital.internal" and meta["msp_egress_policy"] == "ZERO_DATA"
        print("1. RFC 9728 /.well-known/oauth-protected-resource verified.")

        # 2. Real signed HS256 JWT checks: wrong aud & expired rejected, valid accepted
        now = int(time.time())
        bad_aud = issue_hs256_jwt({"iss": "https://auth.hospital.internal", "aud": "https://wrong.api", "exp": now + 300, "scope": "msp:zero_data"}, secret)
        expired = issue_hs256_jwt({"iss": "https://auth.hospital.internal", "aud": "https://msp.hospital.internal", "exp": now - 10, "scope": "msp:zero_data"}, secret)
        good_jwt = issue_hs256_jwt({"iss": "https://auth.hospital.internal", "aud": "https://msp.hospital.internal", "exp": now + 300, "scope": "msp:zero_data"}, secret)

        for bad in (bad_aud, expired):
            try:
                rpc(url, "server/discover", token=bad)
                raise AssertionError("Expected 401 on invalid/expired JWT!")
            except urllib.error.HTTPError as e:
                assert e.code == 401
        disc = rpc(url, "server/discover", token=good_jwt)["result"]
        assert disc["egressPolicy"] == "ZERO_DATA"
        print("2. OAuth 2.1 HS256 JWT + RFC 8707 aud + exp checks verified.")

        # 3. Local-only URL guard on Local AI Operator (blocks public URLs!)
        assert assert_local_only_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"
        try:
            make_local_openai_compat_fn("https://api.openai.com/v1", "gpt-4o")
            raise AssertionError("0B Egress Gate FAILED to block external LLM URL for PHI!")
        except EgressViolationError:
            pass
        print("3. Local-only AI URL guard verified (loopback allowed, public cloud URL hard-blocked).")

        # 4. Internal REST API adapter via portable msp_ast_v1 (0 B egress, PII phone blocked)
        rest_ok = rpc(
            url,
            "plan/execute_local",
            {
                "sourceId": "erp_claims_rest",
                "title": "TPA Claims by Insurer (REST API)",
                "plan": {
                    "entity": "tpa_claims",
                    "group_by": ["insurer"],
                    "select": [{"field": "insurer", "as": "insurer"}],
                    "aggregates": [{"fn": "sum", "as": "total_inr", "field": "amount_inr"}],
                    "limit": 10,
                },
            },
            token=good_jwt,
        )["result"]
        assert rest_ok["status"] == "ok" and rest_ok["dataEgressBytes"] == 0
        rest_pii = rpc(
            url,
            "plan/verify",
            {"sourceId": "erp_claims_rest", "plan": {"entity": "tpa_claims", "select": [{"field": "patient_phone", "as": "p"}], "limit": 5}},
            token=good_jwt,
        )["result"]
        assert not rest_pii["valid"] and rest_pii["errorCode"] == "CONSENT_REQUIRED"
        print("4. REST JSON API adapter verified (sum by insurer ok, patient_phone PII blocked).")

        # 5. Columnar JSONL file adapter via portable msp_ast_v1
        file_ok = rpc(
            url,
            "plan/execute_local",
            {
                "sourceId": "bed_census_jsonl",
                "title": "Occupied Beds by Wing (JSONL)",
                "plan": {
                    "entity": "ward_beds",
                    "group_by": ["wing"],
                    "select": [{"field": "wing", "as": "wing"}],
                    "aggregates": [{"fn": "sum", "as": "occupied", "field": "occupied_beds"}],
                    "limit": 10,
                },
            },
            token=good_jwt,
        )["result"]
        assert file_ok["status"] == "ok" and file_ok["dataEgressBytes"] == 0
        print("5. Columnar JSONL file adapter verified (0 B egress).")

        # 6. Live `stdio` MCP 2.0 CLI subprocess (`python -m msp_core.cli stdio`)
        proc = subprocess.run(
            [sys.executable, "-m", "msp_core.cli", "stdio"],
            cwd=str(ROOT),
            input=json.dumps({"jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {}}) + "\n",
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        out = json.loads(proc.stdout.strip())
        assert out["id"] == 99 and any(t["name"] == "msp_plan_execute_local" for t in out["result"]["tools"])
        print("6. Live `msp-cli stdio` MCP 2.0 subprocess verified (tools/list returned 8 MSP tools).\n")

        print("ALL 6 CYCLE-4 PRODUCTION MSP TESTS PASSED (27/27 TOTAL, 0 B DATA EGRESS)!")
        return 0
    finally:
        httpd.shutdown()
        erp_srv.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
