# TODO — MSP (Model Structure Protocol)

## Cycle 1: Universal Research, Spec v0.1 & N=1 Real Estate Proof
- [x] Initialize `msp` git repo with Clover hygiene (`README.md`, `TODO.md`, `GROWTH.md`, `.gitignore`)
- [ ] Research universal data-structure & query-plan standards (MCP JSON-RPC, JSON Schema, Substrait, Apache Arrow, OpenAPI, HL7 FHIR, differential privacy / k-anonymity profiles)
- [ ] Draft `SPEC.md` (MSP v0.1): universal Structure IR, wire methods, Zero-Data Egress Invariant, Error-Without-Data-Leak protocol, and Threat Model
- [ ] Run independent architectural & security audit via `clover-reviewer` before implementation
- [ ] Build `N = 1` Python MSP runtime + Postgres adapter and run live queries against `tn_analytics` (Real Estate / Hospitals / Schools) with **0 bytes of real row data** sent to the LLM
- [ ] Record exact observations, capabilities, and real failures in `GROWTH.md`

## Cycle 2: Fix N=1 Gaps & Multi-Domain Validation (N=10)
- [ ] Address every real failure found in Cycle 1 (dirty values, join ambiguity, zero-data error diagnostics, unit/currency clarity)
- [ ] Add second & third adapters (CSV/Parquet + Healthcare HL7 FHIR synthetic schema) to prove universality beyond SQL
- [ ] Build deterministic `0B` Zero-Data Egress Gate (verifies outbound MSP payloads contain zero PII/row leaks)

## Cycle 3: Packaging & Interop
- [ ] Optional MCP-to-MSP bridge (so existing MCP clients can discover MSP servers while enforcing zero-data return)
- [ ] Local UI renderer (direct browser/table/chart output from `local/execute` without routing results back through cloud AI)
