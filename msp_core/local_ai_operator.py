"""MSP v0.2.1 Hybrid Local On-Prem AI Operator (`localAiOperators`).

Solves the unstructured clinical text / imaging boundary WITHOUT breaking
Zero-Data Egress:
- Frontier AI plans the pipeline via MSP structure + skills.
- When a step requires reading unstructured `phi_clinical` notes, MSP requires
  an out-of-band local DPDP/ABDM consent token (obtained via MRTR URL-Mode
  Elicitation).
- Once consented, the unstructured operator executes STRICTLY inside the local
  hospital firewall (pluggable local LLM or deterministic local tagger), renders
  results directly to the authorized Human UI, and returns a Zero-Data Receipt
  (`dataEgressBytes: 0`) to the frontier AI.
"""

from __future__ import annotations

import base64
import html
import ipaddress
import json
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .ast_engine import extract_path
from .egress_gate import EgressViolationError, bucket_exec_ms, bucket_row_count, validate_egress


def assert_local_only_url(base_url: str) -> str:
    """Hard Zero-Data Egress guard: local AI endpoints MUST resolve to loopback or RFC 1918 private LAN."""
    parsed = urllib.parse.urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        raise EgressViolationError("Invalid local AI endpoint URL")
    if host in ("localhost", "127.0.0.1", "::1"):
        return base_url.rstrip("/")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_private:
            return base_url.rstrip("/")
    except ValueError:
        if host.endswith(".local") or host.endswith(".internal"):
            return base_url.rstrip("/")
    raise EgressViolationError(f"0B Egress Gate blocked external AI endpoint host '{host}' for PHI local operator")


def make_local_openai_compat_fn(base_url: str, model: str, timeout_s: float = 15.0) -> Callable[[str], str]:
    """Create a local-only OpenAI-compatible clinical tagger (Ollama / llama.cpp / vLLM / HG4)."""
    safe_base = assert_local_only_url(base_url)

    def _call(note_text: str) -> str:
        req_body = json.dumps(
            {
                "model": model,
                "temperature": 0.0,
                "max_tokens": 24,
                "messages": [
                    {"role": "system", "content": "Return 1-3 short clinical category tags only, comma-separated. No PII."},
                    {"role": "user", "content": note_text[:1000]},
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{safe_base}/chat/completions",
            data=req_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data["choices"][0]["message"]["content"]).strip()[:64]

    return _call


def make_local_vlm_openai_compat_fn(
    base_url: str,
    model: str,
    prompt: str = "Analyze this medical scan image and return a 1-line structured triage tag (no patient PII).",
    timeout_s: float = 30.0,
) -> Callable[[Path], str]:
    """Create a local-only Multimodal Vision operator (Ollama Qwen-VL / MedGemma / vLLM / HG4).

    Enforces `assert_local_only_url` so scan/X-ray pixels NEVER leave loopback or private LAN.
    """
    safe_base = assert_local_only_url(base_url)

    def _call_vlm(image_path: Path) -> str:
        raw_bytes = image_path.read_bytes()
        ext = image_path.suffix.lower().lstrip(".") or "png"
        mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        req_body = json.dumps(
            {
                "model": model,
                "temperature": 0.0,
                "max_tokens": 48,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                        ],
                    }
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{safe_base}/chat/completions",
            data=req_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data["choices"][0]["message"]["content"]).strip()[:120]

    return _call_vlm


def run_local_vlm_operator(
    records: List[Dict[str, Any]],
    image_path_field: str,
    group_field: str,
    results_dir: Path,
    vlm_fn: Callable[[Path], str],
    title: str = "On-Prem Local GPU Scan Triage",
    limit: int = 20,
) -> Dict[str, Any]:
    """Run local Vision model over hospital scan files -> Human-UI sink -> 0 B Receipt."""
    t0 = time.perf_counter()
    out_rows: List[Dict[str, Any]] = []
    for rec in records[: max(1, min(limit, 100))]:
        grp = str(extract_path(rec, group_field) or "General")
        img_str = str(extract_path(rec, image_path_field) or "")
        img_path = Path(img_str)
        finding = vlm_fn(img_path) if img_path.exists() else "SCAN_FILE_MISSING"
        out_rows.append({"department": grp, "scan_file": img_path.name, "triage_finding": finding})

    exec_ms = (time.perf_counter() - t0) * 1000.0
    run_id = f"run_{uuid.uuid4()}"
    results_dir.mkdir(parents=True, exist_ok=True)
    trs = "".join(
        f"<tr><td>{html.escape(r['department'])}</td><td>{html.escape(r['scan_file'])}</td>"
        f"<td><strong>{html.escape(r['triage_finding'])}</strong></td></tr>"
        for r in out_rows
    )
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,sans-serif;background:#faf8f2;color:#132018;margin:24px;}}
.badge{{display:inline-block;background:#e6f2ec;color:#1b5e46;padding:3px 10px;border-radius:99px;font-weight:700;font-size:12px;}}
table{{border-collapse:collapse;width:100%;margin-top:14px;background:#fff;border:1px solid #d9d3c3;}}
th,td{{padding:8px 10px;border-bottom:1px solid #ebe6d9;text-align:left;font-size:13px;}}th{{background:#1b5e46;color:#fff;}}</style>
</head><body>
<span class="badge">MSP On-Prem GPU Vision Triage &middot; 0 Pixels Left Firewall &middot; 0 B sent to Frontier AI</span>
<h2>{html.escape(title)}</h2>
<p style="font-size:12px;color:#53665b;">Run: {run_id} &middot; {len(out_rows)} scans &middot; {exec_ms:.1f} ms (local GPU only)</p>
<table><thead><tr><th>department</th><th>scan_file</th><th>triage_finding</th></tr></thead><tbody>{trs}</tbody></table>
</body></html>"""
    (results_dir / f"{run_id}.html").write_text(doc, encoding="utf-8")

    receipt = {
        "status": "ok",
        "runId": run_id,
        "resultHandle": f"local://results/{run_id}",
        "renderedTo": "local_html",
        "rowCountBucket": bucket_row_count(len(out_rows), touches_sensitive=True),
        "executionBucket": bucket_exec_ms(exec_ms),
        "outputSchema": [
            {"name": "department", "type": "utf8"},
            {"name": "scan_file", "type": "utf8"},
            {"name": "triage_finding", "type": "utf8"},
        ],
        "dataEgressBytes": 0,
    }
    return validate_egress("plan/execute_local", receipt)


def default_local_clinical_tagger(note_text: str) -> str:
    """Deterministic local fallback tagger (replaceable by on-prem Ollama / HG4)."""
    low = (note_text or "").lower()
    tags = []
    if "hypertension" in low:
        tags.append("Hypertension")
    if "post-op" in low or "recovery" in low:
        tags.append("Post-Op Recovery")
    return ", ".join(tags) if tags else "General Review"


def run_local_ai_operator(
    records: List[Dict[str, Any]],
    text_field: str,
    group_field: str,
    results_dir: Path,
    title: str = "Local On-Prem Clinical Note Tagger",
    local_fn: Optional[Callable[[str], str]] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Run an unstructured text operator strictly on-prem -> Human-UI sink -> 0 B Receipt."""
    fn = local_fn or default_local_clinical_tagger
    t0 = time.perf_counter()

    counts: Dict[tuple, int] = {}
    for rec in records[: max(1, min(limit, 500))]:
        grp = str(extract_path(rec, group_field) or "Unknown")
        note = str(extract_path(rec, text_field) or "")
        tag = fn(note)
        counts[(grp, tag)] = counts.get((grp, tag), 0) + 1

    out_rows = sorted(
        [{"group_label": k[0], "extracted_tag": k[1], "case_count": v} for k, v in counts.items()],
        key=lambda r: -r["case_count"],
    )
    exec_ms = (time.perf_counter() - t0) * 1000.0
    run_id = f"run_{uuid.uuid4()}"

    results_dir.mkdir(parents=True, exist_ok=True)
    trs = "".join(
        f"<tr><td>{html.escape(str(r['group_label']))}</td>"
        f"<td>{html.escape(str(r['extracted_tag']))}</td>"
        f"<td>{r['case_count']}</td></tr>"
        for r in out_rows
    )
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,sans-serif;background:#faf8f2;color:#132018;margin:24px;}}
.badge{{display:inline-block;background:#e6f2ec;color:#1b5e46;padding:3px 10px;border-radius:99px;font-weight:700;font-size:12px;}}
table{{border-collapse:collapse;width:100%;margin-top:14px;background:#fff;border:1px solid #d9d3c3;}}
th,td{{padding:8px 10px;border-bottom:1px solid #ebe6d9;text-align:left;font-size:13px;}}th{{background:#1b5e46;color:#fff;}}</style>
</head><body>
<span class="badge">MSP On-Prem Local AI Operator &middot; PHI Never Left Firewall &middot; 0 B sent to Frontier AI</span>
<h2>{html.escape(title)}</h2>
<p style="font-size:12px;color:#53665b;">Run: {run_id} &middot; {len(out_rows)} tag groups &middot; {exec_ms:.1f} ms (local on-prem only)</p>
<table><thead><tr><th>group_label</th><th>extracted_tag</th><th>case_count</th></tr></thead><tbody>{trs}</tbody></table>
</body></html>"""
    (results_dir / f"{run_id}.html").write_text(doc, encoding="utf-8")

    receipt = {
        "status": "ok",
        "runId": run_id,
        "resultHandle": f"local://results/{run_id}",
        "renderedTo": "local_html",
        "rowCountBucket": bucket_row_count(len(out_rows), touches_sensitive=True),
        "executionBucket": bucket_exec_ms(exec_ms),
        "outputSchema": [
            {"name": "group_label", "type": "utf8"},
            {"name": "extracted_tag", "type": "utf8"},
            {"name": "case_count", "type": "int64"},
        ],
        "dataEgressBytes": 0,
    }
    return validate_egress("plan/execute_local", receipt)
