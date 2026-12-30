# Contributing to MSP (Model Structure Protocol)

Thank you for helping make **Zero-Data AI** practical, verifiable, and safe for hospitals, banks, and regulated organizations!

MSP is developed in the open using **Clover Cycles** (`Context → Direction → Execution → Outcome → Growth`), where every real-world bug, bypass, or limitation is recorded honestly in [`GROWTH.md`](GROWTH.md).

---

## Ways You Can Support & Contribute

1. **Red-Team Zero-Data Egress (Highest Impact):**
   - Try to break [`msp_core/egress_gate.py`](msp_core/egress_gate.py), [`msp_core/verifier.py`](msp_core/verifier.py), or [`msp_core/ast_engine.py`](msp_core/ast_engine.py).
   - Found a blind-oracle side channel, SQL AST bypass, or schema leakage path? Open an issue (or report privately via [`SECURITY.md`](SECURITY.md)).
2. **Build Universal Adapters:**
   - Help expand MSP beyond PostgreSQL, HL7 FHIR R4, CSV, REST, and JSONL/Parquet — e.g., **MySQL, SQLite, DuckDB, GraphQL, SAP/ERP, India ABDM consent webhooks**, or **TypeScript / Rust / Go** MSP runtimes.
3. **Test on Your Real Schema (Zero Real Rows Shared):**
   - Point MSP at your own database/FHIR schema, run an AI agent strictly through `POST /msp`, and share what worked and what broke!
4. **Support the Project:**
   - Star the repository, share [https://cloverframework.com/msp/](https://cloverframework.com/msp/) with CISOs, hospital IT leads, and AI engineers, and join issue discussions.

---

## Pull Request Workflow (`main` Is Protected)

Direct pushes to `main` are restricted. All changes go through Pull Requests with passing CI (`msp-ci`):

1. **Fork & branch** from `main`:
   ```bash
   git checkout -b feat/your-change
   ```
2. **Run tests locally before opening a PR:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   python tests/test_cycle3_extensions.py
   python tests/test_cycle4_production.py
   ```
3. **Zero-Leak Discipline:**
   - Never commit real patient/customer rows, `.env` files, private IPs, hostnames, or API keys.
   - Keep `dataEgressBytes == 0` strictly enforced on every outbound MSP wire response.
4. **Update `GROWTH.md`** if your PR fixes a real failure or adds a new adapter/invariant.
5. **Open a Pull Request** against `main` — once `msp-ci` passes and review is complete, it will be squash-merged.
