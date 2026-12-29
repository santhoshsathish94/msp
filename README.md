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

## What Works Today (Cycles 1–3 — Verified `21 / 21` Tests, `0 B` Egress)

| Layer | Implementation | Verified Scope |
| :--- | :--- | :--- |
| **Protocol Spec** | [SPEC.md](SPEC.md) (`v0.2.1`) | Stateless MCP 2.0 alignment, 6 Wire Invariants, Universal Structure IR (flat + recursive nested `children`), Threat Model |
| **Fail-Closed `0B` Egress Gate** | [msp_core/egress_gate.py](msp_core/egress_gate.py) | Strict JSON Schema validation (`additionalProperties: false`), coarsened buckets, fixed-enum `policyReason`, `dataEgressBytes == 0` |
| **Static SQL AST Allowlist** | [msp_core/verifier.py](msp_core/verifier.py) | `sqlglot` AST allowlist (blocks `SELECT *`, `pg_stats`, `pg_stat_activity`, `pg_sleep`, `COPY`, multi-statement, `WITH RECURSIVE`, PII predicates) |
| **Universal `msp_ast_v1` Engine** | [msp_core/ast_engine.py](msp_core/ast_engine.py) | Portable JSON plans + cross-entity joins (`Encounter ↔ Patient`) + recursive per-leaf sensitivity (`Patient.address.city` allowed vs `Patient.address.line` & `Patient.name.family` blocked) |
| **3 Domain Adapters** | PostgreSQL ([server.py](msp_core/server.py)), HL7 FHIR R4 ([fhir_hospital.py](msp_core/adapters/fhir_hospital.py)), Tabular CSV ([tabular_csv.py](msp_core/adapters/tabular_csv.py)) | Real Estate/Hospital Postgres + Synthetic Hospital EHR FHIR R4 + Pharmacy CSV |
| **MCP 2.0 Stateless HTTP Server** | [msp_core/http_server.py](msp_core/http_server.py) | `POST /msp` JSON-RPC 2.0 + dual-bound `tools/call` + Async `tasks/*` + MRTR URL-Mode Elicitation + OAuth 2.1 Bearer hook + localhost Human-UI sink (`GET /results/<run_id>`) |
| **Hybrid On-Prem Local AI** | [msp_core/local_ai_operator.py](msp_core/local_ai_operator.py) | Consent-gated on-prem operator for unstructured `phi_clinical` notes — PHI never leaves firewall (`0 B` to frontier AI) |

---

## Quickstart (Local Zero-Data Test)

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run the FHIR R4 + CSV + Postgres + MCP 2.0 HTTP test suite
# (Set MSP_TEST_DSN if testing against a local PostgreSQL database)
python tests/test_cycle2_universal.py
```

---

## Honest Limits & Open Cycle 4 Roadmap (Help Us Break It!)

This project is developed in the open using **Clover Cycles** (see [GROWTH.md](GROWTH.md) for every real success *and* every failure we hit along the way). **Next open items (Cycle 4):**
1. **Real JWT/JWKS OAuth 2.1 validation** + live ABDM/DPDP consent webhook integration.
2. **Live on-prem LLM backend** (Ollama / llama.cpp / HG4) plugged into `local_ai_operator.py` for clinical notes & imaging.
3. **Parquet/DuckDB & REST/GraphQL adapters** + a `stdio` MCP 2.0 CLI entrypoint (`msp-cli`).

**Found a side-channel, bypass, or schema blind spot?** Please open an issue — trying to break Zero-Data Egress is the fastest way to make MSP bulletproof.

## License
MIT — see [LICENSE](LICENSE).
