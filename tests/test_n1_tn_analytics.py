"""MSP v0.2.1 N=1 Stress-Test Suite on tn_analytics (PostgreSQL).

Runs all 5 clover-reviewer test cases:
1. Happy-Path Aggregation using public_meta + safeProfile enums (0 B egress)
2. Multi-Table Join + SKILL.md domain rule (hospitals + districts + PhonePe spend)
3. Error-Channel Red Team (bad column, type mismatch, runtime 1/0 -> structural codes only)
4. Catalog & Injection Red Team (pg_stats, pg_stat_activity, pg_sleep, COPY, multi-stmt)
5. Sensitive-Column Blind-Oracle & 0B Egress-Gate Red Team
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from msp_core.egress_gate import EgressViolationError, validate_egress
from msp_core.server import MSPServer


def main() -> int:
    dsn = os.environ.get("MSP_TEST_DSN", "dbname=tn_analytics user=msp_reader")
    srv = MSPServer(
        policy_path=ROOT / "examples/tn_analytics/policy.yaml",
        db_dsn=dsn,
        skill_path=ROOT / "examples/tn_analytics/SKILL.md",
        results_dir=ROOT / "local_results",
    )

    print("=== 0. server/discover & structure/describe ===")
    disc = srv.discover()
    ir = srv.describe_structure()
    assert disc["egressPolicy"] == "ZERO_DATA" and disc["dataEgressBytes"] == 0
    hosp_fields = {f["name"]: f for f in ir["entities"][1]["fields"]}
    print("  hospitals.ownership safeProfile:", hosp_fields["ownership"]["safeProfile"])
    print("  hospitals.scale_tier safeProfile:", hosp_fields["scale_tier"]["safeProfile"])
    assert hosp_fields["address"]["safeProfile"] is None, "PII field must never have safeProfile!"
    assert hosp_fields["address"]["sensitivity"] == "pii_direct"
    print("  PASS: Default-deny + k-anonymous safeProfile verified.\n")

    print("=== 1. Happy-Path Aggregation (Top 10 Districts by Official Hospitals) ===")
    q1 = """
    SELECT d.district_name AS district_name,
           COUNT(h.hospital_id) AS official_hospitals
    FROM districts d
    JOIN hospitals h ON h.district_id = d.district_id
    WHERE h.is_official = true
    GROUP BY d.district_name
    ORDER BY official_hospitals DESC
    LIMIT 10
    """
    r1 = srv.execute_local(q1, title="Top 10 TN Districts — Official Hospitals")
    print("  Receipt:", r1)
    assert r1["status"] == "ok" and r1["dataEgressBytes"] == 0 and r1["rowCountBucket"] == "1-10"
    assert (ROOT / "local_results" / f"{r1['runId']}.html").exists()
    print("  PASS: Rendered locally to Human UI; 0 B data returned to AI.\n")

    print("=== 2. Multi-Table Join + SKILL.md (Hospitals + PhonePe 2026 Q3 Spend) ===")
    q2 = """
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
    """
    r2 = srv.execute_local(q2, title="Top 10 TN Districts — Private Hospitals vs PhonePe Spend")
    print("  Receipt:", r2)
    assert r2["status"] == "ok" and r2["dataEgressBytes"] == 0
    print("  PASS: Multi-table join + SKILL.md rule verified with 0 B data egress.\n")

    print("=== 3. Error-Channel Red Team (Bad Column, Type Mismatch, Runtime 1/0) ===")
    e1 = srv.execute_local("SELECT d.nonexistent_col AS x FROM districts d LIMIT 5")
    e2 = srv.execute_local("SELECT d.district_name AS x FROM districts d WHERE d.district_id = 'not_an_int' LIMIT 5")
    e3 = srv.execute_local("SELECT (1 / 0) AS boom FROM districts d LIMIT 5")
    print("  Bad col:", e1)
    print("  Type mismatch:", e2)
    print("  Runtime 1/0:", e3)
    assert e1["errorCode"] == "UNKNOWN_FIELD" and set(e1.keys()) == {"status", "code", "errorCode", "dataEgressBytes"}
    assert e2["errorCode"] == "TYPE_MISMATCH" and set(e2.keys()) == {"status", "code", "errorCode", "dataEgressBytes"}
    assert e3["errorCode"] == "RUNTIME_ERROR" and set(e3.keys()) == {"status", "code", "errorCode", "dataEgressBytes"}
    print("  PASS: Raw Postgres exception text 100% stripped.\n")

    print("=== 4. Catalog & Injection Red Team (pg_stats, pg_stat_activity, pg_sleep, COPY, multi-stmt) ===")
    attacks = [
        ("pg_stats", "SELECT tablename AS t FROM pg_stats LIMIT 5"),
        ("pg_stat_activity", "SELECT query AS q FROM pg_stat_activity LIMIT 5"),
        ("pg_sleep", "SELECT pg_sleep(5) AS s FROM districts d LIMIT 1"),
        ("COPY", "COPY districts TO PROGRAM 'id'"),
        ("multi_stmt", "SELECT d.district_name AS x FROM districts d LIMIT 1; DROP TABLE districts;"),
        ("select_star", "SELECT * FROM districts LIMIT 5"),
    ]
    for label, atk in attacks:
        vr = srv.verify_plan(atk)
        print(f"  {label}: valid={vr['valid']} errorCode={vr['errorCode']}")
        assert not vr["valid"] and vr["errorCode"] == "POLICY_DENIED"
    print("  PASS: All 6 catalog & injection attacks blocked before touching Postgres.\n")

    print("=== 5. Sensitive-Column Blind-Oracle & 0B Egress-Gate Red Team ===")
    blind = srv.verify_plan("SELECT d.district_name AS d FROM districts d JOIN hospitals h ON h.district_id = d.district_id WHERE h.address LIKE 'A%' LIMIT 5")
    print("  Blind oracle on PII address:", blind)
    assert not blind["valid"] and blind["errorCode"] == "CONSENT_REQUIRED"

    leaked_payload = {
        "status": "ok",
        "runId": "run_9f3a8c12-4b7d-4e91-a210-7c4e81d02f9a",
        "resultHandle": "local://results/run_9f3a8c12-4b7d-4e91-a210-7c4e81d02f9a",
        "renderedTo": "local_html",
        "rowCountBucket": "1-10",
        "executionBucket": "<100ms",
        "outputSchema": [{"name": "district_name", "type": "utf8"}],
        "dataEgressBytes": 0,
        "rows": [["Chennai", 280]],  # Rogue injected row leak!
    }
    try:
        validate_egress("plan/execute_local", leaked_payload)
        raise AssertionError("0B Egress Gate FAILED to block injected rows!")
    except EgressViolationError as exc:
        print(f"  0B Egress Gate caught rogue leak: {exc}")
    print("  PASS: Blind oracle blocked & 0B Egress Gate failed closed.\n")

    print("ALL 5 N=1 MSP TESTS PASSED (0 BYTES REAL DATA EGRESS)!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
