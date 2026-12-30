<p align="center">
  <img src="assets/msp-logo.svg" alt="MSP — Model Structure Protocol" width="110" height="110" />
</p>

<h1 align="center">Model Structure Protocol (MSP)</h1>

<p align="center">
  <strong>Structure out. Executable plan in. Zero real data ever moves or gets accessed by external AI.</strong>
</p>

<p align="center">
  <a href="https://cloverframework.com/msp/"><strong>Interactive Walkthrough (cloverframework.com/msp)</strong></a> &middot;
  <a href="SPEC.md"><strong>Protocol Spec (v0.2.1)</strong></a> &middot;
  <a href="#how-to-use-msp"><strong>Quickstart</strong></a> &middot;
  <a href="GROWTH.md"><strong>Real-World Proof &amp; Growth Log</strong></a>
</p>

---

## Why We Built MSP

Hospitals, banks, and regulated enterprises want to use frontier AI to build dashboards, run analytics, automate workflows, and modernize systems — **but they cannot let sensitive data leave their boundary**.

- Under laws like India's **DPDP Act** (up to ₹250 Cr penalty), **HIPAA**, and **GDPR**, even "anonymized" patient or customer rows can often be re-identified from age, diagnosis, date, and location.
- Legal *"we don't train on your data"* clauses are not enough when organizations need a **technical, auditable guarantee** that external AI never accesses or receives raw records.

**MSP is not here to replace MCP.**  
MCP connects AI models to tools and context. **MSP works natively alongside MCP 2.0** (`server/discover`, `tools/call`, `tasks/*`, MRTR Elicitation, OAuth 2.1) with one focused mission: **avoiding data movement and external AI access to raw data altogether.**

Because structures (tables, FHIR resource shapes, API schemas, allowed categories) are common and non-identifying, an AI rarely needs to see real rows to write exact queries, build full dashboards, or orchestrate local workflows.

---

## How MSP Works

```text
[Inside Your Firewall — Real Patient, Financial, or Enterprise Data]
        │
        │  1. STRUCTURE ONLY (structure/describe + skills/read)
        │     Table/FHIR/API schemas, nested sensitivity rules,
        │     k-anonymous safe enums, & synthetic test fixtures.
        │     0 real rows ever leave.
        ▼
   [Frontier AI]  ── never accesses or sees a single real record
        │
        │  2. EXECUTABLE PLAN (plan/verify -> plan/execute_local)
        │     Portable msp_ast_v1 JSON or read-only SQL + UI spec.
        ▼
[Local MSP Runtime + Fail-Closed 0B Egress Gate]
        │  3. Verifies AST & sensitivity policy, executes locally,
        │     renders directly to the authorized Human UI (session-bound),
        │     and logs to a SHA-256 hash-chained DPDP audit ledger.
        │     Returns ONLY a Zero-Data Receipt (dataEgressBytes: 0) to AI.
```

### What About Unstructured Scans, X-Rays & Clinical Notes?
Structure alone cannot read pixels or handwritten doctor notes. For those fields (`phi_clinical`, `dicom_image`, `pdf_scan`), MSP requires out-of-band human DPDP consent (via MCP 2.0 **MRTR URL-Mode Elicitation**) and dispatches the file **strictly over loopback or private LAN** to a **local on-prem GPU Vision/Text model** (`local_vlm/execute` / `local_ai/execute`). Any public cloud URL is hard-blocked by the `0B` Egress Gate.

---

## How to Use MSP

### 1. Install
```bash
git clone https://github.com/santhoshsathish94/msp.git
cd msp
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Run as an MCP 2.0 Server (`stdio` or Streamable HTTP)
```bash
# Plug directly into any MCP 2.0 desktop/IDE client over stdio:
python -m msp_core.cli stdio

# Or run as a stateless Streamable HTTP server + local Human-UI sink:
python -m msp_core.cli serve --host 127.0.0.1 --port 8765
```

### 3. Declare Your Data Boundary (`policy.yaml`)
Every column defaults to **`restricted`** (default-deny). You explicitly allowlist only safe metadata (`public_meta`) and metrics (`internal_metric`), while keeping names, addresses, phones, and clinical notes locked (`pii_direct` / `phi_clinical`):

```yaml
sourceId: my_hospital_db
kThreshold: 20
maxLimit: 500

entities:
  encounters:
    fields:
      department:    { sensitivity: public_meta, profileEnum: true }
      length_of_stay:{ sensitivity: internal_metric }
      patient_name:  { sensitivity: pii_direct }     # Never profiled, never queried without consent
      clinical_note: { sensitivity: phi_clinical }   # Local on-prem GPU operator only
```

### 4. Universal Across 5 Data Paradigms
| Data Source | Adapter | Plan Language |
| :--- | :--- | :--- |
| **PostgreSQL / Relational SQL** | [msp_core/server.py](msp_core/server.py) + [verifier.py](msp_core/verifier.py) | Static `sqlglot` AST-verified `sql_readonly` |
| **HL7 FHIR R4 (Hospital EHR)** | [msp_core/adapters/fhir_hospital.py](msp_core/adapters/fhir_hospital.py) | Portable `msp_ast_v1` (nested per-leaf PII/PHI + joins) |
| **Tabular CSV** | [msp_core/adapters/tabular_csv.py](msp_core/adapters/tabular_csv.py) | Portable `msp_ast_v1` |
| **Internal REST APIs & JSONL / Parquet** | [msp_core/adapters/rest_and_files.py](msp_core/adapters/rest_and_files.py) | Portable `msp_ast_v1` |
| **Medical Scans, X-Rays & Clinical Notes** | [msp_core/local_ai_operator.py](msp_core/local_ai_operator.py) | Consent-gated `local_vlm/execute` & `local_ai/execute` (local GPU only) |

---

## Proof It Works in Reality — Side by Side

Can an AI build a real, complex spatial analytics web application **without ever seeing a single real row of data**? We tested the exact same Tamil Nadu 38-district analytics task two ways:

| Built With Direct Data Access (Gemini Neon) | Built Blindly With MSP Only (Gemini Helium — `0 B` Data Seen) |
| :---: | :---: |
| ![Built with direct data access](assets/proof-direct-neon.png) | ![Built blindly with MSP only](assets/proof-msp-helium.png) |
| Full direct DB & row access ([live demo](https://santhoshsathish94.github.io/realestate-tn/analytics.html)) | **0 MCP tools · 0 existing code · 0 real rows seen** ([live demo](https://santhoshsathish94.github.io/realestate-tn/msp-blind.html) · `88` audit-logged MSP calls, `dataEgressBytes == 0`) |

1. **Blind Zero-Data App Build (Right):** A fresh **Gemini Helium** agent (lighter model, 2 blind cycles) saw only `structure/describe`, `skills/read`, `structure/sample_synthetic`, and `plan/verify`. While the left build had richer custom visuals from a larger model (**Gemini Neon**) over many iterations, the lighter Helium + MSP build still delivered **every core functional requirement** (`38` districts, `2,168` official hospitals, `1,843` CBSE schools, PhonePe trends, Top 5 picks, `17 / 17` verified SQL queries, `0` console errors) with **`0 B` real data egress** — proving MSP delivers the required work without moving data.
2. **Live Local GPU Medical Scan Triage:** Hosted `Qwen/Qwen2.5-VL-3B-Instruct` on a private RTX 3090 (`:8080`) and processed a synthetic Chest X-ray report PNG locally (`5.2s` → `HIGH: Mild right lower lobe opacity suggestive of pneumonia.`) with `0` pixels leaving the GPU boundary.
3. **Automated Security & Egress Suite (`37 / 37` passing):** Blocks `pg_stats`, `pg_stat_activity`, `pg_sleep`, `COPY`, `SELECT *`, blind-oracle PII predicates, rogue row injections, cross-user result viewing (`403`), and tampered audit logs.

---

## Documentation, Support & Contributing
- **Interactive Walkthrough:** [https://cloverframework.com/msp/](https://cloverframework.com/msp/)
- **Full Wire Specification:** [SPEC.md](SPEC.md) (`v0.2.1`)
- **How to Contribute & Support:** [CONTRIBUTING.md](CONTRIBUTING.md) *(red-team Zero-Data Egress, build new adapters, test on your schema, or star & share)*
- **Security & Side-Channel Reporting:** [SECURITY.md](SECURITY.md)
- **Transparent Experiment & Bug Log:** [GROWTH.md](GROWTH.md) *(every success and every real failure we fixed)*
- **Open Backlog:** [TODO.md](TODO.md) — `main` is protected by Pull Requests + automated `msp-ci` checks.

## License
MIT — see [LICENSE](LICENSE).
