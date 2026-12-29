# GROWTH.md — MSP Growth Triad

> *Work reveals truth; expectation hides it.* Every cycle records **what was attempted**, **what worked**, and **what did not work**.

---

## Cycle 0 — Problem Discovery & Repo Initialization (2026-12-30)
- **Attempted:** Analyzed why hospitals (under India's DPDP Act ₹250 Cr liability & HIPAA) reject frontier AI even with anonymization proxies and "no-training" clauses, and whether a "Model Structure Protocol (MSP)" already exists.
- **Worked:** Confirmed via web research that while schema-only/semantic-layer MCP patterns exist in fragments, **no open protocol enforces Zero-Data Egress at the wire level** (standard MCP `tools/call` returns data rows back into the LLM context).
- **Did Not Work / Known Boundaries to Test:**
  1. Pure DDL/schema alone cannot handle dirty real-world column values (e.g., `"M"` vs `"Male"` vs `"1"`) — needs safe structural profiling (`k`-anonymity / enum thresholds).
  2. Unstructured clinical notes and medical scans (MRI/X-ray) cannot be solved by structure alone — will require a hybrid local-model operator inside the firewall.
  3. Real-world `N = 1` testing on our own multi-table Postgres database (`tn_analytics`) is required before assuming what else breaks.

---

## Cycle 1 — MCP 2.0-Aligned Spec v0.2.1 + Reviewer Audit + `N = 1` Real Estate Postgres Proof (2026-12-30)
- **Attempted:**
  1. Aligned `SPEC.md` (v0.2.1) with **MCP 2.0 (`2026-07-28` Stateless Core)** — stateless `server/discover`, per-request `_meta`, dual-bound MCP 2.0 `tools/call` aliases, `outputSchema`, `SKILL.md` playbooks, and Cycle 2 hooks for Tasks & MRTR Elicitation.
  2. Audited `SPEC.md` via `clover-reviewer` before coding and applied all 5 security/design fixes (closed blind-oracle side channels, replaced SQL denylist with `sqlglot` AST allowlist + least-privilege `msp_reader` role, default-deny sensitivity, snapshot `k`-anonymous `safeProfile`, recursive nested IR fields for FHIR/Parquet).
  3. Built `msp_core/` (`egress_gate.py`, `verifier.py`, `server.py`) and ran a 5-case live `N = 1` stress test against our real Tamil Nadu Real Estate / Hospital / School PostgreSQL database (`tn_analytics`).
- **Worked:**
  - **5 / 5 `N = 1` stress tests passed with `dataEgressBytes == 0`:**
    1. Default-deny sensitivity + snapshot `k`-anonymous `safeProfile` (`k = 20`) exported clean enums for `hospitals.ownership` & `hospitals.scale_tier` while keeping `address` (`pii_direct`) completely unprofiled.
    2. Top-10 district aggregation & 3-table join (`districts + hospitals + district_economics_quarterly`) executed locally in `<100ms` via read-only `msp_reader`, rendered directly to local HTML Human-UI sink, and returned only Zero-Data Receipts.
    3. Error-channel red team (`UNKNOWN_FIELD`, `TYPE_MISMATCH`, runtime `1/0`) stripped 100% of raw Postgres error text.
    4. Catalog & injection red team (`pg_stats`, `pg_stat_activity`, `pg_sleep(5)`, `COPY ... TO PROGRAM`, `; DROP TABLE`, `SELECT *`) blocked 6/6 statically before touching Postgres.
    5. Blind-oracle predicate on PII (`WHERE h.address LIKE 'A%'`) returned `CONSENT_REQUIRED`, and the `0B` Egress Gate failed closed on a rogue injected `rows` payload.
- **Did Not Work / Real Gaps Discovered for Cycle 2:**
  1. **`safeProfile` proved indispensable:** Our initial `SKILL.md` guessed `ownership = 'Private'`, but real data stores `'private'` (lowercase). Without `safeProfile`, zero-data queries silently return empty results on real-world casing/category mismatches.
  2. **AST operator false positive (`exp.And`):** `sqlglot`'s `find_all(exp.Func)` initially matched `AND`, causing a false `POLICY_DENIED` until logical/comparison operators (`Binary/Unary/Connector/Predicate`) were skipped.
  3. **Aliased column type inference bug:** In `verifier.py`, `d.total_population AS total_population` wraps `exp.Column` inside `exp.Alias`, causing `outputSchema` to report `utf8` instead of `int64`. Fix in Cycle 2 by unwrapping `exp.Alias.this`.
  4. **Opaque `POLICY_DENIED` diagnostics:** Returning only `POLICY_DENIED` without a safe fixed-enum `policyReason` (e.g., `DISALLOWED_FUNCTION`, `MISSING_LIMIT`, `SELECT_STAR`) makes AI self-correction harder. Add a fixed zero-data enum in Cycle 2.
  5. **Still SQL-only so far:** Universal adapters (Parquet/DuckDB via `msp_ast_v1`/Substrait, HL7 FHIR nested schema, REST API, and local on-prem model operator for unstructured notes) are queued for Cycle 2–3.
