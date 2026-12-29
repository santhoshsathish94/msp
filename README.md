# MSP — Model Structure Protocol

> **Structure out. Executable plan in. Zero real data ever leaves your boundary.**

MSP (Model Structure Protocol) is an open, universal protocol — companion to MCP (Model Context Protocol) — designed for regulated and privacy-sensitive organizations (hospitals under **DPDP / HIPAA**, banks, enterprises, and government agencies) that want frontier AI intelligence **without ever sending a single row of real data across their firewall**.

## Core Invariant (Zero-Data Egress)
1. **Structure Out (`structure/describe`):** The local MSP server exports *only* structural blueprints (schemas, types, foreign keys, units, safe k-anonymous enum profiles, capability manifests) — **0 real rows, 0 PII/PHI**.
2. **Plan In (`plan/submit`):** The AI returns a declarative or compiled executable plan (e.g., parameterized read-only SQL, Substrait/JSON-AST, FHIR query, or UI chart spec) against that structure.
3. **Local Verify & Execute (`plan/verify` → `local/execute`):** The local MSP runtime deterministically verifies safety (read-only, RBAC, consent, no exfiltration channels), executes on real data inside the organization's boundary, and renders results **directly to the authorized human UI** — never returning raw rows to the cloud AI.

## Project Approach (Clover Cycles)
We build MSP strictly through **Clover Cycles (`Context → Direction → Execution → Outcome → Growth`)**:
- **Cycle 1 (`N = 1`):** Universal structure research → `SPEC.md` v0.1 → `clover-reviewer` audit → real `N = 1` end-to-end test on our existing Tamil Nadu Real Estate / Hospital / School PostgreSQL database (`tn_analytics`) to observe what works and what breaks in reality.
- **Cycle 2 (`N = 10`):** Fix real failures discovered in `N = 1` (e.g., dirty enum values, spatial/GIS joins, multi-step errors without leaking data, hospital FHIR/EHR schema adapter).
- **Cycle 3 (Universal Adapters):** SQL (Postgres/MySQL/SQLite), Files (Parquet/CSV/Arrow), APIs (OpenAPI/REST), Healthcare (HL7 FHIR), and optional on-prem local model handoff for unstructured text/imaging.

## Repo Layout
- `README.md` — Overview & invariants
- `TODO.md` — Live Clover cycle backlog
- `GROWTH.md` — Growth Triad (*Attempted / Worked / Did Not Work*)
- `SPEC.md` — MSP v0.1 Universal Protocol Specification *(Cycle 1)*
