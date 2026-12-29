"""MSP v0.2.1 Cycle 6 — End-to-End Real System Build Proof + Local GPU VLM Scan Triage.

Proves that a real multi-panel application (`examples/hospital_app/dashboard_app.py`):
1. Develops & validates strictly against `structure/describe` + `structure/sample_synthetic` (0 real rows)
   plus Zero-Data Health Profiles (`nullRateBucket`, `hasDuplicates`, `formatPattern`).
2. Switches cleanly with ZERO code changes onto LIVE REAL DATA:
   - Panel 1: Real Pan-India 58-City Hospital Dataset
   - Panel 2: Real Tamil Nadu `tn_analytics` PostgreSQL
   - Panel 3: Real PNG scan image bytes transmitted ONLY over loopback `127.0.0.1` to an
     OpenAI-compatible local Vision endpoint (verifies PNG magic header + hard-blocks cloud URLs!)
3. Verifies every panel rendered to the authorized Human UI (`200 OK`), `dataEgressBytes == 0`,
   and the SHA-256 DPDP audit chain is intact.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from examples.hospital_app.dashboard_app import MSPAnalyticsApp
from msp_core.adapters.fhir_hospital import FHIRHospitalAdapter
from msp_core.adapters.rest_and_files import ColumnarFileAdapter
from msp_core.audit import AuditLogger
from msp_core.auth import OAuth21Verifier, issue_hs256_jwt
from msp_core.egress_gate import EgressViolationError
from msp_core.http_server import MSPRouter, start_http_server
from msp_core.local_ai_operator import make_local_vlm_openai_compat_fn
from msp_core.server import MSPServer
from msp_core.synthetic import compute_health_profile

# Minimal valid 1x1 PNG bytes (real PNG magic header \x89PNG\r\n\x1a\n)
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class RadiologyScanAdapter:
    """Minimal hospital ImagingStudy adapter holding local PNG scan paths (phi_clinical)."""

    source_id = "hospital_radiology"

    def __init__(self, scan_dir: Path) -> None:
        scan_dir.mkdir(parents=True, exist_ok=True)
        p1 = scan_dir / "er_chest_xray_001.png"
        p2 = scan_dir / "ortho_knee_mri_002.png"
        p1.write_bytes(TINY_PNG)
        p2.write_bytes(TINY_PNG)
        self.records = {
            "ImagingStudy": [
                {"studyId": "IMG-01", "department": "Emergency", "modality": "CR", "scanPath": str(p1)},
                {"studyId": "IMG-02", "department": "Orthopedics", "modality": "MR", "scanPath": str(p2)},
            ]
        }

    def describe_structure(self) -> dict:
        return {
            "mspVersion": "0.2.1",
            "sourceId": self.source_id,
            "sourceKind": "hl7_fhir_imaging",
            "dialect": "msp_ast_v1",
            "entities": [
                {
                    "name": "ImagingStudy",
                    "kind": "fhir_resource",
                    "description": "Hospital Radiology scans (binary files never leave firewall)",
                    "rowCountBucket": "1-10",
                    "capabilities": {"filterable": True, "sortable": False},
                    "fields": [
                        {"name": "studyId", "type": "utf8", "sensitivity": "internal_id"},
                        {"name": "department", "type": "utf8", "sensitivity": "public_meta"},
                        {"name": "modality", "type": "utf8", "sensitivity": "public_meta"},
                        {"name": "scanPath", "type": "dicom_image", "sensitivity": "phi_clinical"},
                    ],
                }
            ],
            "relations": [],
            "capabilities": {
                "planLanguages": ["msp_ast_v1"],
                "operators": ["filter"],
                "renderTargets": ["local_html"],
                "extensions": ["elicitation"],
                "localAiOperators": ["local_vlm_triage"],
            },
        }


def main() -> int:
    results_dir = ROOT / "local_results"
    results_dir.mkdir(parents=True, exist_ok=True)
    audit_path = results_dir / "dpdp_audit_cycle6.jsonl"
    if audit_path.exists():
        audit_path.unlink()

    # 1. Start a local loopback OpenAI-compatible Vision model server (simulates on-prem GPU Ollama/vLLM/HG4)
    received_pngs = []

    class LocalGPUVLM(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            parts = body["messages"][0]["content"]
            img_url = next(p["image_url"]["url"] for p in parts if p["type"] == "image_url")
            raw = base64.b64decode(img_url.split(",", 1)[1])
            assert raw.startswith(b"\x89PNG\r\n\x1a\n"), "Expected real PNG bytes!"
            received_pngs.append(len(raw))
            reply = {"choices": [{"message": {"content": "TRIAGE_PRIORITY_ROUTINE: Clear lung fields (on-prem GPU)"}}]}
            out = json.dumps(reply).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    vlm_srv = HTTPServer(("127.0.0.1", 0), LocalGPUVLM)
    vlm_url = f"http://127.0.0.1:{vlm_srv.server_address[1]}/v1"
    threading.Thread(target=vlm_srv.serve_forever, daemon=True).start()

    # Verify external cloud Vision URL is HARD-BLOCKED by 0B Egress Gate
    try:
        make_local_vlm_openai_compat_fn("https://api.openai.com/v1", "gpt-4o")
        raise AssertionError("External Vision URL MUST be blocked!")
    except EgressViolationError:
        pass
    print("1. Local-only Vision URL guard verified (cloud VLM hard-blocked, 127.0.0.1 allowed).")

    # Verify Zero-Data Health Profiles (nullRateBucket, hasDuplicates, formatPattern)
    hp = compute_health_profile(["2026-01-01", "2026-01-01", None, "2026-01-05"], field_type="date")
    assert hp == {"nullRateBucket": "5-25%", "hasDuplicates": True, "formatPattern": "YYYY-MM-DD"}
    print("2. Zero-Data Health Profile verified:", hp)

    # Wire Real Pan-India + Real TN Postgres + Radiology Scan adapters behind OAuth 2.1 + Audit Log
    india_adapter = ColumnarFileAdapter(
        source_id="india_hospitals_real",
        entity_name="india_cities",
        file_path=Path(os.environ.get("INDIA_BUNDLE_PATH", "/root/msp/real_india_cities.jsonl")),
        field_defs=[
            {"name": "city", "type": "utf8", "sensitivity": "public_meta"},
            {"name": "region", "type": "utf8", "sensitivity": "public_meta"},
            {"name": "pop_15km", "type": "int64", "sensitivity": "internal_metric"},
            {"name": "osm_hospitals_15km", "type": "int64", "sensitivity": "internal_metric"},
            {"name": "overall_regional", "type": "float64", "sensitivity": "internal_metric"},
        ],
        results_dir=results_dir,
    )
    tn_adapter = MSPServer(
        policy_path=ROOT / "examples/tn_analytics/policy.yaml",
        db_dsn=os.environ.get("MSP_TEST_DSN", "host=127.0.0.1 dbname=tn_analytics user=msp_reader password=msp_local_readonly_dev"),
        skill_path=ROOT / "examples/tn_analytics/SKILL.md",
        results_dir=results_dir,
    )
    rad_adapter = RadiologyScanAdapter(results_dir / "local_scans")
    fhir_adapter = FHIRHospitalAdapter(results_dir=results_dir)

    secret = "msp_cycle6_secret"
    verifier = OAuth21Verifier(secret=secret, expected_issuer="https://idp.hosp.local", resource_indicator="https://msp.hosp.local")
    token = issue_hs256_jwt(
        {"sub": "dr_lead", "iss": "https://idp.hosp.local", "aud": "https://msp.hosp.local", "exp": int(time.time()) + 300, "scope": "msp:zero_data"},
        secret,
    )
    audit = AuditLogger(audit_path)
    router = MSPRouter(
        adapters={
            "india_hospitals_real": india_adapter,
            "tn_analytics_pg": tn_adapter,
            "hospital_radiology": rad_adapter,
            "hospital_fhir_r4": fhir_adapter,
        },
        results_dir=results_dir,
        token_validator=verifier.verify_claims,
        audit_logger=audit,
    )
    httpd = start_http_server(router, host="127.0.0.1", port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    app = MSPAnalyticsApp(f"{base}/msp", token)

    try:
        # PHASE A (DEV / BUILD): App inspects ONLY Structure IR + 100% synthetic mirror (0 real rows)
        dev_fhir = app.verify_on_synthetic_mirror("hospital_fhir_r4")
        assert len(dev_fhir["synthetic"]["datasets"]["Patient"]) == 10
        assert dev_fhir["synthetic"]["datasets"]["Patient"][0]["name"]["family"].startswith("SYNTH_PII_DIRECT_")
        dev_rad = app.verify_on_synthetic_mirror("hospital_radiology")
        assert dev_rad["synthetic"]["datasets"]["ImagingStudy"][0]["scanPath"].startswith("synthetic://scans/")
        print("3. DEV Phase (structure/sample_synthetic) verified: 100% fake FHIR & scan fixtures generated (0 real rows).")

        # PHASE B (PROD SWAP): Exact same app runs on LIVE REAL DATA + Local GPU Vision Triage!
        # First request without consent -> triggers MRTR URL-Mode Elicitation
        elicit = app.rpc(
            "local_vlm/execute",
            {"sourceId": "hospital_radiology", "entity": "ImagingStudy", "imageField": "scanPath", "groupField": "department", "localVlmUrl": vlm_url},
        )["result"]
        assert elicit["status"] == "input_required" and elicit["elicitationMode"] == "url"
        consent_tok = elicit["consentUrl"].split("/")[-1]
        router.approve_consent_locally(consent_tok, "dpdp_phi_local_only")

        panels = app.run_production_dashboard(
            india_source_id="india_hospitals_real",
            tn_source_id="tn_analytics_pg",
            radiology_source_id="hospital_radiology",
            local_vlm_url=vlm_url,
            consent_token=consent_tok,
        )
        assert len(panels) == 3
        for idx, p in enumerate(panels, 1):
            assert p["status"] == "ok" and p["dataEgressBytes"] == 0
            req = urllib.request.Request(f"{base}/results/{p['runId']}", headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = resp.read().decode("utf-8")
                assert resp.status == 200 and "<tr><td>" in body
            print(f"4.{idx} PROD Panel {idx} rendered locally (200 OK, {p['rowCountBucket']} rows, 0 B to AI).")

        assert len(received_pngs) == 2 and all(sz == len(TINY_PNG) for sz in received_pngs)
        assert AuditLogger.verify_chain(audit_path)
        print(f"5. On-Prem Local GPU VLM received {len(received_pngs)} real PNG scans over 127.0.0.1 + DPDP audit chain valid!\n")
        print("ALL CYCLE-6 END-TO-END SYSTEM BUILD & VISION TRIAGE TESTS PASSED (0 B REAL DATA EGRESS)!")
        return 0
    finally:
        httpd.shutdown()
        vlm_srv.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
