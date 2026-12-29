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
