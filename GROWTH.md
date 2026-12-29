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

---

## Cycle 2 — Universal Multi-Domain (`msp_ast_v1` + HL7 FHIR R4 + CSV) & MCP 2.0 Stateless HTTP (2026-12-30)
- **Attempted:**
  1. Fixed both Cycle 1 gaps: unwrapped `exp.Alias.this` in `verifier.py` for exact `int64`/`float64` typing and added a fixed-enum `policyReason` (`SELECT_STAR`, `DISALLOWED_FUNCTION`, `RESTRICTED_FIELD`, etc.) to `VERIFY_SCHEMA` & `ERROR_SCHEMA`.
  2. Built the portable engine-agnostic **`msp_ast_v1`** verifier & local executor (`msp_core/ast_engine.py`) with recursive dotted-path sensitivity resolution over nested IR `children`.
  3. Added two non-SQL adapters using the exact same `msp_ast_v1` plan language: **HL7 FHIR R4 Hospital EHR** (`msp_core/adapters/fhir_hospital.py`) and **Tabular CSV** (`msp_core/adapters/tabular_csv.py`).
  4. Built the **MCP 2.0 (`2026-07-28`) Stateless Streamable HTTP Server** (`msp_core/http_server.py`) with dual-bound `tools/list` + `tools/call` (`structuredContent`) and a local-only Human-UI HTML sink (`GET /results/<run_id>`).
- **Worked:**
  - **15 / 15 tests passed (`5` Cycle 1 + `10` Cycle 2) with `dataEgressBytes == 0`:**
    - One stateless server routed seamlessly across **3 different paradigms**: PostgreSQL (`tn_analytics_pg`), nested HL7 FHIR R4 (`hospital_fhir_r4`), and flat CSV (`pharmacy_csv`).
    - Nested FHIR per-leaf DPDP/HIPAA enforcement worked cleanly: `Patient.address.city` (`public_meta`) ran local analytics while `Patient.address.line` (`pii_direct`) and `Encounter.clinicalNote` (`phi_clinical`) were blocked (`CONSENT_REQUIRED` + `RESTRICTED_FIELD`).
    - **Real-world proof of the `0B` Egress Gate:** During testing, a developer positional-argument slip accidentally placed `"Unknown column 'd.nonexistent_col'"` into `policyReason` — and the fail-closed `0B` Egress Gate **immediately blocked the outbound response** before a single free-text byte could escape!
- **Did Not Work / Remaining Gaps for Cycle 3:**
  1. `msp_ast_v1` does not yet support cross-entity joins (e.g., `Encounter` joined to `Patient` inside FHIR) or geospatial `dwithin` predicates.
  2. `http_server.py` does not yet enforce OAuth 2.1 + RFC 8707 tokens, async `tasks/*` polling, or MRTR URL-Mode Elicitation for live DPDP/ABDM consent flows.
  3. Local on-prem model handoff (`localAiOperators`) for unstructured `phi_clinical` notes/imaging is still unimplemented.

---

## Cycle 3 — Cross-Entity FHIR Joins, MCP 2.0 Tasks & Elicitation, OAuth 2.1 Hook & On-Prem Local AI Operator (2026-12-30)
- **Attempted:**
  1. Added cross-entity `join` support to universal `msp_ast_v1` (`ast_engine.py`) and wired `Encounter.subjectId → Patient.id` in `FHIRHospitalAdapter`.
  2. Implemented MCP 2.0 **Async Tasks** (`async: true`, `tasks/status`, `tasks/cancel`), **MRTR URL-Mode Elicitation** (`local://consent/dpdp/<token>`), and an optional **OAuth 2.1 + RFC 8707 Bearer** guard (`401` + `WWW-Authenticate: Bearer resource_metadata=...`) in `http_server.py` + `egress_gate.py`.
  3. Built the **Hybrid On-Prem Local AI Operator** (`msp_core/local_ai_operator.py`) so frontier AI can orchestrate consent-gated clinical note tagging strictly inside the hospital firewall (`0 B` to frontier AI).
- **Worked:**
  - **21 / 21 tests passed (`5` Cycle 1 + `10` Cycle 2 + `6` Cycle 3) with `dataEgressBytes == 0`:**
    - FHIR cross-entity join `Encounter ↔ Patient.gender` executed locally while attempting to sneak out `Patient.name.family` through the join was blocked (`CONSENT_REQUIRED` + `RESTRICTED_FIELD`).
    - OAuth 2.1 Bearer guard returned `401` with `WWW-Authenticate` when missing/invalid.
    - Async Tasks (`task_<uuid>`) polled cleanly to `completed` with a Zero-Data Receipt.
    - MRTR URL-Mode Elicitation gated `Encounter.clinicalNote` (`phi_clinical`) until out-of-band local DPDP consent was approved, then ran the local on-prem clinical tagger directly into the Human-UI HTML sink (`0 B` to frontier AI).
- **Did Not Work / Caught by `0B` Egress Gate:**
  - **SQL-centric entity regex caught in real time:** `checkedEntities` originally reused `^[a-z_][a-z0-9_]{0,63}$`, which rejected HL7 FHIR's PascalCase resource name `'Patient'`. Fixed cleanly by separating `ENTITY_IDENT_RE` (`^[A-Za-z_][A-Za-z0-9_]{0,63}$`) from snake_case `SAFE_IDENT_RE` for output aliases.
  - **Next open frontier (Cycle 4 / Community Issues):** Real JWT/JWKS OAuth 2.1 signature validation, live Ollama/llama.cpp/HG4 adapter for `local_ai_operator.py`, Parquet/DuckDB + REST/GraphQL adapters, and `stdio` MCP 2.0 CLI entrypoint.

---

## Cycle 4 — OAuth 2.1 JWT + RFC 9728, Local-Only AI Guard, REST/JSONL Adapters & `stdio` CLI (2026-12-30)
- **Attempted:**
  1. Built pure-stdlib OAuth 2.1 HS256 JWT verifier (`msp_core/auth.py`) with RFC 8707 `aud` Resource Indicator, RFC 9207 `iss`, `exp`, and `scope` checks + RFC 9728 `/.well-known/oauth-protected-resource` discovery endpoint.
  2. Added `make_local_openai_compat_fn` + `assert_local_only_url` in `msp_core/local_ai_operator.py` so on-prem LLM backends (Ollama / llama.cpp / vLLM / HG4) are hard-restricted to loopback/RFC 1918 private LAN hosts.
  3. Added `RESTJsonAdapter` (internal ERP/Billing REST endpoints) and `ColumnarFileAdapter` (JSONL + optional Parquet via `pyarrow`) in `msp_core/adapters/rest_and_files.py`.
  4. Added `msp-cli` (`msp_core/cli.py` + `pyproject.toml`) supporting both MCP 2.0 `stdio` (`python -m msp_core.cli stdio`) and Streamable HTTP (`python -m msp_core.cli serve`).
- **Worked:**
  - **27 / 27 tests passed across Cycles 1–4 (`0 B` data egress):**
    - 5 data paradigms unified: PostgreSQL, HL7 FHIR R4, Tabular CSV, Internal REST JSON API, and Columnar JSONL/Parquet.
    - Wrong `aud` and expired JWTs rejected (`401`), valid RFC 8707 JWT accepted (`200`).
    - Public cloud LLM URL (`https://api.openai.com/v1`) hard-blocked by `0B` Egress Gate when wired to the PHI local operator; `http://127.0.0.1:11434/v1` allowed.
    - Live `stdio` subprocess returned all 8 dual-bound MCP 2.0 MSP tools.
- **Did Not Work / Open Community Work:**
  - `OAuth21Verifier` currently verifies HS256 (stdlib zero-dep); asymmetric RS256/ES256 JWKS key rotation is left for community PRs / production IdP integration (e.g., Keycloak / Entra / Okta).
  - Parquet reading requires optional `pyarrow` (`pip install pyarrow`); JSONL works out of the box with zero extra dependencies.

---

## Cycle 5 — Hospital DPDP Production Hardening & Real-Data End-to-End Proofs (2026-12-30)
- **Attempted:**
  1. Built append-only SHA-256 hash-chained DPDP Audit Ledger (`msp_core/audit.py`) with deterministic tamper verification (`AuditLogger.verify_chain()`).
  2. Added asymmetric **RS256 / JWKS** verification to `OAuth21Verifier` (`msp_core/auth.py`) and wired **session-bound `/results/<run_id>` authorization** (`sub` owner check) into `http_server.py`.
  3. Ran live real-data end-to-end tests on **Test 2** (Real Pan-India 58-City Hospital Dataset — OurAirports + Kontur India + PhonePe 2026 Q3 + OSM) and **Test 1** (Real Tamil Nadu `tn_analytics` PostgreSQL — `12,000+` hospitals + `1,330` PhonePe quarters).
- **Worked:**
  - **32 / 32 total tests passed across Cycles 1–5 (`dataEgressBytes == 0`):**
    - RS256 signed JWTs verified cleanly for two distinct hospital actors (`dr_ananya`, `dr_vikram`).
    - Session-bound Human-UI sink enforced strict isolation (`Dr A = 200 OK`, `Dr B = 403 Forbidden`, `Unauthenticated = 401 Unauthorized`).
    - Both real datasets (Pan-India 58 cities + TN Postgres) executed in `<100ms`, rendered directly to the local HTML sink, and returned `0 B` of real data to the AI.
    - Hash-chained DPDP audit log verified clean and detected a 1-word tamper immediately.
- **Did Not Work / Real Lesson:**
  - Initially assumed `"Chennai"` would appear in TN's Top 10 districts by per-user PhonePe spend (`spend_per_user_inr`) — real data proved otherwise (smaller high-spend industrial/remittance districts outrank Chennai per user), reinforcing why assertions must test structural invariants rather than guessed data values.

---

## Cycle 6 — End-to-End Real App Build Proof (`sample_synthetic` + Health Profiles + Local GPU Vision Operator) (2026-12-30)
- **Attempted:**
  1. Built `structure/sample_synthetic` + Zero-Data Health Profiles (`nullRateBucket`, `hasDuplicates`, `formatPattern`) in `msp_core/synthetic.py` so AI agents can build and test full applications strictly on synthetic fixtures without touching production rows.
  2. Added Multimodal Local Vision Operator (`local_vlm/execute`, `make_local_vlm_openai_compat_fn`, `run_local_vlm_operator`) in `msp_core/local_ai_operator.py` + `http_server.py`, hard-restricted to loopback / RFC 1918 private LAN via `assert_local_only_url`.
  3. Built a standalone 3-panel app (`examples/hospital_app/dashboard_app.py`) developed against synthetic fixtures and swapped with zero code changes onto real Pan-India 58-City data, real TN `tn_analytics` Postgres, and real PNG scan images routed to a local OpenAI-compatible Vision endpoint.
- **Worked:**
  - **37 / 37 tests passed across Cycles 1–6 (`dataEgressBytes == 0`):**
    - External cloud VLM URL (`https://api.openai.com/v1`) hard-blocked by `0B` Egress Gate; loopback `127.0.0.1` OpenAI-compatible VLM received real PNG scan bytes (`\x89PNG` verified) after MRTR URL-Mode DPDP consent.
    - Exact unmodified `MSPAnalyticsApp` validated on 100% synthetic FHIR/scan fixtures in DEV mode, then rendered all 3 real PROD panels (`200 OK`, session-bound, hash-chained DPDP audit valid, `0 B` to AI).
- **Did Not Work / Caught During Testing:**
  1. `test_cycle6_e2e_system.py` initially omitted starting the `httpd.serve_forever` background thread, causing the test harness to block until fixed.
  2. `synthetic.py` initially checked `phi_clinical` sensitivity before `dicom_image` field type, producing `"SYNTH_PHI_CLINICAL_1"` instead of `"synthetic://scans/scan_001.png"`. Swapped check order and re-verified cleanly.
  3. No live NVIDIA GPU server was currently running on our test host, so the multimodal VLM wire protocol was verified against a real loopback OpenAI-compatible HTTP VLM server receiving real PNG bytes — ready to point at any live GPU (`Ollama qwen2.5vl / medgemma`, `vLLM`, `llama.cpp`, or `HG4`) by changing only `localVlmUrl`.

---

## Cycle 7 — Blind Zero-Data App Build Experiment + Live RTX 3090 Vision Model Proof (2026-12-30)
- **Attempted:**
  1. Hosted `Qwen/Qwen2.5-VL-3B-Instruct` (`sdpa`) on a local/private RTX 3090 GPU (`:8080`) and ran a live multimodal medical scan PNG report through the OpenAI-compatible Vision endpoint (`0` pixels leaving the GPU boundary).
  2. Ran a **strict blind zero-data experiment**: launched a fresh **Gemini Helium (High)** subagent in a brand-new empty repo (`msp-tn-blind-app`) with **zero access to existing code and zero real data rows** — only `POST /msp` (`structure/describe`, `skills/read`, `structure/sample_synthetic`, `plan/verify`) — and tasked it to build a complete Tamil Nadu Spatial Analytics web app (Leaflet map, 38 districts, hospitals, CBSE schools, PhonePe spend trend, Top 5 picks).
  3. Tested the blind-built app live in a real browser (`1440×900`) against real PostgreSQL data (`8.40 Cr` population, `2,168` official hospitals, `1,843` CBSE schools, `1,330` PhonePe quarters), then fed strictly structural feedback (0 real rows) for Cycle 2.
- **Worked:**
  - **Live RTX 3090 Vision Model (`Qwen/Qwen2.5-VL-3B-Instruct`):** Read a synthetic chest X-ray report PNG locally in `5.2s` (cold first inference) and returned: `HIGH: Mild right lower lobe opacity suggestive of pneumonia.` — zero patient PII, zero cloud API calls.
  - **Blind Helium Zero-Data Build (Cycle 1 → Cycle 2):**
    - Built a complete 2-column Clover botanical analytics web app with **0 console errors**, **17 / 17** SQL queries passing `plan/verify`, and **15 / 15** live browser SQL queries returning `200 OK` against real Tamil Nadu PostgreSQL data (`8.40 Cr` pop, `2,168` hospitals, `1,843` CBSE schools, `₹34,415` PhonePe spend/user, Madurai drill-down with `99/99` hospital pins + `52` individual blue CBSE school pins, single-row toolbar, OpenStreetMap basemap).
    - **Total real data rows seen by the AI builder across both cycles:** **`0`** (`dataEgressBytes == 0`).
- **Real MSP Gaps Caught by the Blind Agent & Fixed Immediately:**
  1. **`CASE WHEN` blocked (`DISALLOWED_FUNCTION`):** `sqlglot`'s `exp.Case`/`exp.If` were blocked in `verifier.py` even on `public_meta` columns; fixed in `msp_core/verifier.py`, letting Cycle 2 collapse multi-query counts into clean conditional aggregations.
  2. **Unrealistic `sample_synthetic` bounds:** `lat`/`lon` generated `> 400`, `quarter` generated `30`, and `array` rendered as strings; fixed in `msp_core/synthetic.py` (semantic bounds for `lat`/`lon`/`year`/`quarter` + JSON arrays).
  3. **Missing `schools.lat`/`lon` allowlist:** Default-deny blocked school pins until explicitly allowlisted as `public_meta` in `examples/tn_analytics/policy.yaml`.
  4. **CartoDB basemap watermark (`API KEY REQUIRED`):** Caught in Cycle 1 browser test and switched to standard OpenStreetMap tiles in Cycle 2.
  5. **Triton `gcc` missing `python3.12-dev` on GPU container:** Fixed by installing `python3.12-dev` + `attn_implementation="sdpa"`.
- **Remaining Open Observations for Future Cycles:**
  - Add coarse numeric/temporal ranges (e.g., `year` min/max, order-of-magnitude quantiles) to `safeProfile` so blind agents don't have to guess choropleth color thresholds.
  - Add `SUM(bigint)` → `int64` type inference in `verifier.py`.
