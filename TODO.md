# TODO — MSP (Model Structure Protocol)

## Cycle 1: Universal Research, Spec v0.1 & N=1 Real Estate Proof
- [x] Initialize `msp` git repo with Clover hygiene (`README.md`, `TODO.md`, `GROWTH.md`, `.gitignore`)
- [x] Research universal data-structure & query-plan standards (MCP 2.0 `2026-07-28` Stateless Core, JSON Schema, Substrait, Apache Arrow, OpenAPI, HL7 FHIR, k-anonymity profiles)
- [x] Draft `SPEC.md` (MSP v0.2.1): universal Structure IR, stateless MCP 2.0 alignment, Zero-Data Egress Invariant, Error-Without-Data-Leak protocol, and Threat Model
- [x] Run independent architectural & security audit via `clover-reviewer` before implementation (applied all 5 security & IR fixes)
- [x] Build `N = 1` Python MSP runtime + Postgres adapter and run live 5-case stress test against `tn_analytics` with **0 bytes of real row data** sent to the LLM
- [x] Record exact observations, capabilities, and real failures in `GROWTH.md`

## Cycle 2: Fix N=1 Gaps & Multi-Domain Validation (N=10)
- [x] Address every real failure found in Cycle 1 (aliased `int64` type unwrapping, safe fixed-enum `policyReason`, `sqlglot` operator check)
- [x] Add second & third adapters (HL7 FHIR R4 nested Hospital EHR + Tabular CSV via portable `msp_ast_v1`) to prove universality beyond SQL
- [x] Build deterministic `0B` Zero-Data Egress Gate & MCP 2.0 Stateless Streamable HTTP server (`POST /msp`, dual-bound `tools/call`, `GET /results/<run_id>`) — verified `15 / 15` tests (`0 B` egress)

## Cycle 3: Packaging & Interop
- [ ] Optional MCP-to-MSP bridge (so existing MCP clients can discover MSP servers while enforcing zero-data return)
- [ ] Local UI renderer (direct browser/table/chart output from `local/execute` without routing results back through cloud AI)
