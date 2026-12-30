# Security Policy — MSP (Model Structure Protocol)

Zero-Data Egress (`dataEgressBytes == 0`) is MSP's core guarantee. We take any bypass, side-channel, or leakage vector seriously.

## What Counts as a Security Vulnerability in MSP
- Any query, AST trick, or adapter path that causes **real row values, PII, or PHI** to be returned to an external AI host.
- Any **blind-oracle side channel** (error text echo, timing/count leak) that allows bit-by-bit extraction of restricted fields.
- Any **OAuth 2.1 / RFC 8707 / session-bound `/results/<run_id>`** authorization bypass.
- Any path allowing `local_ai_operator.py` or `local_vlm_operator` to send PHI/scans to a non-local public URL.

## How to Report
- For non-sensitive protocol ideas or test cases, open a GitHub Issue with a minimal reproducible test.
- For sensitive security bypasses, use GitHub's **Private Vulnerability Reporting** (`Security → Advisories → Report a vulnerability`) so we can patch and credit you cleanly.
