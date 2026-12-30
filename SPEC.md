# MSP — Model Structure Protocol Specification (v0.2.1 — Reviewer-Hardened, MCP 2.0 Aligned)

**Status:** Cycle 1 Approved-With-Changes Applied (`N = 1` Real Estate Postgres Pilot Active)  
**Baseline Alignment:** Built natively on **MCP 2.0 (`2026-07-28` Stateless Core)** — Stateless Streamable HTTP / `stdio`, `server/discover`, per-request `_meta`, **Tasks** extension, **Elicitation** (MRTR Form/URL Mode), **Structured Output** (`outputSchema`), **Skills**, and **OAuth 2.1 + RFC 8707**.  
**Wire Binding:** Dual-bound — every MSP operation is exposed both as a canonical JSON-RPC method (`structure/describe`, `plan/verify`, `plan/execute_local`) AND as a standard MCP 2.0 `tools/call` tool (`msp_structure_describe`, `msp_plan_verify`, `msp_plan_execute_local`) with strict `outputSchema`, so existing MCP 2.0 clients can connect with zero custom client code.  
**Core Guarantee:** **Zero-Data Egress** — Real data rows, PII, PHI, and raw values NEVER leave the organization's boundary or enter an external LLM's context window.

---

## 1. Purpose & Relationship to MCP 2.0

MSP is **not** a replacement for MCP. MCP connects AI models to tools and context. **MSP is a Zero-Data boundary companion built on MCP 2.0's stateless core** (`2026-07-28`) specifically for environments where raw data must **never move to or be accessed by external AI** (hospitals under India's **DPDP Act ₹250 Cr** & **HIPAA**, banks, government registries, and regulated enterprises):

- **Shared Foundation:** Stateless JSON-RPC 2.0, Streamable HTTP & `stdio`, `server/discover`, per-request `_meta`, dual-bound `tools/list` + `tools/call` (`structuredContent`), `outputSchema`, `SKILL.md`, Async `tasks/*`, MRTR URL-Mode Elicitation, and OAuth 2.1 + RFC 8707 / 9728.
- **Zero-Data Boundary:** Instead of returning real rows to an external AI context, MSP exports **structure + skills + synthetic fixtures only**, accepts **verified executable plans**, runs them locally inside the firewall, renders directly to the session-bound Human UI, and returns only a **Zero-Data Receipt (`dataEgressBytes == 0`)**.
- **Universal Scope:** One canonical **Universal Structure IR** (flat + recursive nested structs, spatial/reference relations, per-entity capabilities) across SQL, HL7 FHIR R4, CSV/Parquet/JSONL, internal REST APIs, and consent-gated local GPU Vision/Text operators.

---

## 2. The Six Non-Negotiable Wire Invariants

1. **Invariant 1 — Zero Real Rows on the Wire:** No MSP response to an external AI host may ever contain raw record rows, individual IDs, free-text clinical notes, or cell values from `restricted` / `pii_direct` / `phi_clinical` / `financial_secret` fields.
2. **Invariant 2 — Fail-Closed `0B` Egress Gate:** Every outbound JSON-RPC response passes through a deterministic, non-LLM `0B` Egress Gate validating `structuredContent` strictly against the MSP Zero-Data `outputSchema` (`additionalProperties: false`), blocking unexpected keys, row arrays, and oversized/arbitrary strings.
3. **Invariant 3 — Error-Safe & Blind-Oracle-Safe Diagnostics:**
   - Raw database exceptions (which often echo real key values) are **NEVER** forwarded. Errors map strictly to reserved structural codes (`-32020..-32099`: `UNKNOWN_FIELD`, `TYPE_MISMATCH`, `CONSENT_REQUIRED`, `POLICY_DENIED`, `SYNTAX_ERROR`, `RUNTIME_ERROR`, `TIMEOUT`).
   - **No Blind-Oracle Side Channels:** `EMPTY_RESULT` is NOT a distinct error code (return `status: "ok"` with coarse bucket). Sensitive-entity counts `< k` collapse to `"<k"`. Timing returned to the LLM is coarsened (`executionBucket`: `"<100ms"`, `"100ms-1s"`, `"1s+"`); exact milliseconds stay in the local Human UI. Restricted columns cannot appear in `WHERE`/`HAVING`/`CASE` expressions without explicit consent. Execution is rate-limited to **1 plan execution per human turn** (no autonomous LLM retry loops).
4. **Invariant 4 — Strict AST + Role Allowlist (Never a Denylist):**
   - `plan/verify` parses queries with a real SQL AST parser (`sqlglot` / `libpg_query` — never regex) and enforces a **strict allowlist** of single `SELECT`, allowlisted entities, allowlisted columns, allowlisted scalar/aggregate/geo functions, no `SELECT *`, no `pg_catalog`/`pg_stats`/`pg_stat_activity`/`information_schema`, no `WITH RECURSIVE`, and bounded `LIMIT <= 500`.
   - `plan/verify` is strictly static/catalog-only (never leaks `EXPLAIN` row/cost estimates).
   - Local DB execution uses a dedicated read-only role (`SET TRANSACTION READ ONLY`, `statement_timeout = '5000ms'`, `REVOKE` on system stats views).
5. **Invariant 5 — Default-Deny Sensitivity & Static `outputSchema`:**
   - Every unannotated column defaults to `sensitivity: "restricted"` (`safeProfile: null`) until explicitly allowlisted as `public_meta` in `policy.yaml`.
   - `safeProfile` enums are computed from a **static/TTL snapshot** (never live per request, blocking `k-1 → k` differential insertion leaks), capped at `distinct <= 50`, `freq >= k` (default `k = 20`), and bounded value string length.
   - `outputSchema` column names/aliases must strictly match `^[a-z_][a-z0-9_]{0,63}$` (blocking dynamic JSON-key / PIVOT exfiltration).
6. **Invariant 6 — Direct Human-UI Sink & Opaque Handles:** Query results render directly from the local MSP runtime to the authorized local Human UI via a random UUIDv4 handle (`local://results/run_<uuid>`) bound to the human UI session.

---

## 3. Universal Structure IR (`structure/describe`)

To avoid SQL bias and work universally across **SQL, Parquet/Arrow structs, HL7 FHIR resources, REST/GraphQL APIs, and GIS datasets**, the IR supports:
- **Recursive nested fields** (`children` / `itemType`) so FHIR (`Patient.address.line` = `pii_direct` vs `Patient.address.city` = `public_meta`) and Parquet structs enforce per-leaf sensitivity.
- **Multi-paradigm relations** (`exact`, `composite`, `spatial_dwithin`, `spatial_within`, `reference` for REST/FHIR).
- **Per-entity & per-field capability overrides** (`filterable`, `sortable`) for non-SQL APIs.

```json
{
  "mspVersion": "0.2.1",
  "sourceId": "tn_analytics_pg",
  "sourceKind": "relational_sql",
  "dialect": "postgresql",
  "entities": [
    {
      "name": "hospitals",
      "kind": "table",
      "description": "Verified hospital registry with specialty counts and district mapping",
      "rowCountBucket": "1k-10k",
      "capabilities": {"filterable": true, "sortable": true},
      "fields": [
        {"name": "hospital_id", "type": "int64", "primaryKey": true, "sensitivity": "internal_id"},
        {
          "name": "district",
          "type": "utf8",
          "sensitivity": "public_meta",
          "safeProfile": {"kind": "k_anonymous_enum", "kThreshold": 20, "snapshotDate": "2026-12-30", "values": ["Chennai", "Coimbatore"]}
        },
        {
          "name": "address",
          "type": "json_object",
          "sensitivity": "restricted",
          "children": [
            {"name": "line", "type": "utf8", "sensitivity": "pii_direct"},
            {"name": "city", "type": "utf8", "sensitivity": "public_meta"}
          ]
        }
      ]
    }
  ],
  "relations": [
    {"from": ["hospitals.district"], "to": ["districts.district_name"], "cardinality": "N:1", "joinType": "exact"}
  ],
  "capabilities": {
    "planLanguages": ["sql_readonly"],
    "operators": ["filter", "aggregate", "join", "sort", "limit", "geo_haversine_km"],
    "renderTargets": ["table", "bar_chart", "geo_map"],
    "extensions": ["tasks", "elicitation", "skills"],
    "localAiOperators": []
  }
}
```

> **Cycle 1 Honesty Note:** `v0.2.1` proves `sql_readonly` (PostgreSQL `tn_analytics`) end-to-end first (`N = 1`). Engine-agnostic `msp_ast_v1` (Substrait/Arrow), OAuth 2.1 + RFC 8707, async `tasks/*`, MRTR URL-Mode Elicitation, and HL7 FHIR / Parquet / REST adapters are deferred cleanly to Cycle 2 after `N = 1` findings are recorded in `GROWTH.md`.

---

## 4. Stateless Wire Methods & Zero-Data Receipt

Every request carries `_meta: { "mspVersion": "0.2.1", "egressPolicy": "ZERO_DATA" }`.

| Canonical Method | MCP 2.0 Tool Alias | Purpose | Egress |
| :--- | :--- | :--- | :---: |
| `server/discover` | `msp_server_discover` | Stateless manifest (`egressPolicy`, sources, skills, extensions) | `0 B` |
| `structure/list` | `msp_structure_list` | List allowlisted data sources | `0 B` |
| `structure/describe` | `msp_structure_describe` | Export Universal Structure IR (default-deny + snapshot `safeProfile`) | `0 B` |
| `skills/list` & `skills/read` | `msp_skills_list` / `msp_skills_read` | Serve domain `SKILL.md` playbooks (metric formulas, tier meanings) | `0 B` |
| `plan/verify` | `msp_plan_verify` | Static `sqlglot` AST + policy allowlist check (zero DB execution) | `0 B` |
| `plan/execute_local` | `msp_plan_execute_local` | Verify + execute locally (read-only, 5s timeout) + render to Human UI → Zero-Data Receipt | `0 B` |
| `tasks/status` & `tasks/cancel` | `msp_tasks_status` / `msp_tasks_cancel` | Cycle 2 async polling (`taskId`, `state`, `progressBucket`, Zero-Data Receipt on completion) | `0 B` |

### Zero-Data Execution Receipt (`structuredContent`, `additionalProperties: false`)
```json
{
  "status": "ok",
  "runId": "run_9f3a8c12-4b7d-4e91-a210-7c4e81d02f9a",
  "resultHandle": "local://results/run_9f3a8c12-4b7d-4e91-a210-7c4e81d02f9a",
  "renderedTo": "human_ui",
  "rowCountBucket": "1-10",
  "executionBucket": "<100ms",
  "outputSchema": [
    {"name": "district", "type": "utf8"},
    {"name": "hospital_count", "type": "int64"}
  ],
  "dataEgressBytes": 0
}
```
