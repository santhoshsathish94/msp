# MSP — Model Structure Protocol

> **Structure out. Executable plan in. Zero real data ever leaves your boundary.**

**MSP (Model Structure Protocol)** is an open, universal protocol — companion to **MCP 2.0 (`2026-07-28` Stateless Core)** — built for hospitals (**India DPDP Act / HIPAA**), banks, enterprises, and public institutions that want frontier AI intelligence **without sending a single row of real data across their firewall**.

```text
[Inside Your Firewall — Real Patient / Financial / Enterprise Data]
        │
        │  1. STRUCTURE ONLY (Universal IR: schemas, nested fields,
        │     relations, k-anonymous safe enums, domain SKILL.md)
        ▼
   [Frontier AI]  ── never sees a single real row, name, or rupee
        │
        │  2. EXECUTABLE PLAN (portable msp_ast_v1 JSON or read-only SQL)
        ▼
[Local MSP Runtime + Fail-Closed 0B Egress Gate]
        │  3. Verifies AST + sensitivity policy, executes locally,
        │     renders directly to the authorized Human UI.
        │     Returns ONLY a Zero-Data Receipt (dataEgressBytes: 0) to AI.
```

---

## Why MSP? (vs. Standard MCP)
- **Standard MCP (`tools/call`)** is designed to return **real data rows** back into the LLM's context window, forcing organizations to rely on cloud vendor *"we won't train on your data"* clauses.
- **MSP** uses the same modern **MCP 2.0 (`2026-07-28`) stateless core** (`server/discover`, per-request `_meta`, dual-bound `tools/list` + `tools/call` with `structuredContent`, `outputSchema`, `SKILL.md`), **but enforces Zero-Data Egress at the protocol wire level**.
- Every outbound response passes through a deterministic, fail-closed **`0B` Egress Gate** (`additionalProperties: false`) that blocks raw rows, free-text database errors, and blind-oracle side channels before a single byte leaves.

---

## What Works Today (Cycles 1–6 — Verified `37 / 37` Tests, `0 B` Egress)

| Layer | Implementation | Verified Scope |
| :--- | :--- | :--- |
| **Protocol Spec** | [SPEC.md](SPEC.md) (`v0.2.1`) | Stateless MCP 2.0 alignment, 6 Wire Invariants, Universal Structure IR (flat + recursive nested `children`), Threat Model |
| **Fail-Closed `0B` Egress Gate** | [msp_core/egress_gate.py](msp_core/egress_gate.py) | Strict JSON Schema validation (`additionalProperties: false`), coarsened buckets, fixed-enum `policyReason`, `dataEgressBytes == 0` |
| **Static SQL AST Allowlist** | [msp_core/verifier.py](msp_core/verifier.py) | `sqlglot` AST allowlist (blocks `SELECT *`, `pg_stats`, `pg_stat_activity`, `pg_sleep`, `COPY`, multi-statement, `WITH RECURSIVE`, PII predicates) |
| **Universal `msp_ast_v1` Engine** | [msp_core/ast_engine.py](msp_core/ast_engine.py) | Portable JSON plans + cross-entity joins (`Encounter ↔ Patient`) + recursive per-leaf sensitivity (`Patient.address.city` allowed vs `Patient.address.line` & `Patient.name.family` blocked) |
| **Synthetic Mirror & Health** | [msp_core/synthetic.py](msp_core/synthetic.py) | `structure/sample_synthetic` (100% fake fixtures for building/testing apps) + Zero-Data Health Profiles (`nullRateBucket`, `hasDuplicates`, `formatPattern`) |
| **5 Domain Adapters** | PostgreSQL ([server.py](msp_core/server.py)), HL7 FHIR R4 ([fhir_hospital.py](msp_core/adapters/fhir_hospital.py)), Tabular CSV ([tabular_csv.py](msp_core/adapters/tabular_csv.py)), Internal REST API & JSONL/Parquet ([rest_and_files.py](msp_core/adapters/rest_and_files.py)) | Real TN Postgres + Real Pan-India 58-City dataset + Hospital EHR FHIR R4 + Pharmacy CSV + TPA Claims REST API |
| **MCP 2.0 HTTP + `stdio` CLI** | [msp_core/http_server.py](msp_core/http_server.py) & [msp_core/cli.py](msp_core/cli.py) | `POST /msp`, `msp-cli stdio`, dual-bound `tools/call`, Async `tasks/*`, MRTR URL-Mode Elicitation, session-bound `GET /results/<run_id>` (`200`/`403`/`401`) |
| **OAuth 2.1 RS256/HS256 + RFC 8707/9728** | [msp_core/auth.py](msp_core/auth.py) | Asymmetric RS256/JWKS & HS256 JWT `aud` (Resource Indicator), `iss`, `exp`, `scope` + `/.well-known/oauth-protected-resource` |
| **Tamper-Evident DPDP Audit Log** | [msp_core/audit.py](msp_core/audit.py) | Append-only SHA-256 hash-chained JSONL ledger (`verify_chain()`), logs actors/runs/blocks with `0` PII |
| **On-Prem Local Text & GPU Vision AI** | [msp_core/local_ai_operator.py](msp_core/local_ai_operator.py) | Consent-gated `local_ai/execute` (clinical notes) & `local_vlm/execute` (medical scans/X-rays via local Ollama / vLLM / HG4) — hard loopback/private-LAN-only guard (`0 B` to frontier AI) |
| **End-to-End Example App** | [examples/hospital_app/dashboard_app.py](examples/hospital_app/dashboard_app.py) | 3-panel app built on `sample_synthetic` and swapped with 0 code changes onto live Pan-India + TN Postgres + local PNG scan triage |

---

## Quickstart (Local Zero-Data Test & MCP 2.0 CLI)

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run all 4 test suites (Cycles 1–4)
python tests/test_cycle3_extensions.py
python tests/test_cycle4_production.py

# Or start the MCP 2.0 server directly:
python -m msp_core.cli stdio
python -m msp_core.cli serve --host 127.0.0.1 --port 8765
```

---

## Honest Limits & Open Community Backlog (Help Us Break It!)

This project is developed in the open using **Clover Cycles** (see [GROWTH.md](GROWTH.md) for every real success *and* every failure we hit along the way). **Open items for community PRs:**
1. **Asymmetric RS256/ES256 JWKS verification** for external IdPs (Keycloak, Entra, Okta).
2. **Live India ABDM / HIE-CM consent webhook** integration for hospital production deployments.
3. **GraphQL & DuckDB adapters** plus TypeScript / Rust MSP server implementations.

**Found a side-channel, bypass, or schema blind spot?** Please open an issue — trying to break Zero-Data Egress is the fastest way to make MSP bulletproof.

## License
MIT — see [LICENSE](LICENSE).
