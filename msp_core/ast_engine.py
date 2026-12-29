"""MSP v0.2.1 Universal Engine-Agnostic Plan Verifier & Local Executor (`msp_ast_v1`).

Runs the EXACT same declarative JSON query plan across nested HL7 FHIR JSON,
flat CSV/Parquet/JSONL files, or REST collections — enforcing recursive per-leaf
sensitivity, strict operator allowlists, bounded LIMIT, and Zero-Data Egress.
"""

from __future__ import annotations

import html
import re
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .egress_gate import (
    SAFE_IDENT_RE,
    STRUCTURAL_ERROR_CODES,
    bucket_exec_ms,
    bucket_row_count,
    validate_egress,
)
from .verifier import RESTRICTED_SENSITIVITIES, VerifyResult

_IDENT_RE = re.compile(SAFE_IDENT_RE)
ALLOWED_OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in"}
ALLOWED_AGGS = {"count", "sum", "avg", "min", "max"}


def flatten_ir_fields(fields: List[Dict[str, Any]], prefix: str = "") -> Dict[str, Dict[str, Any]]:
    """Recursively index flat & nested (FHIR/Parquet struct) IR fields by dotted path."""
    out: Dict[str, Dict[str, Any]] = {}
    for f in fields:
        path = f"{prefix}.{f['name']}" if prefix else f["name"]
        out[path] = f
        if f.get("children"):
            out.update(flatten_ir_fields(f["children"], path))
    return out


def extract_path(record: Dict[str, Any], path: str) -> Any:
    """Resolve dotted path over nested dicts / single-item FHIR lists."""
    cur: Any = record
    for part in path.split("."):
        if isinstance(cur, list):
            cur = cur[0] if cur else None
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def verify_ast_plan(
    plan: Dict[str, Any],
    structure_ir: Dict[str, Any],
    max_limit: int = 500,
) -> VerifyResult:
    if not isinstance(plan, dict):
        return VerifyResult(False, "SYNTAX_ERROR", "INVALID_AST", "Plan must be a JSON object")

    entity_name = plan.get("entity")
    entities_by_name = {e["name"]: e for e in structure_ir.get("entities", [])}
    if not isinstance(entity_name, str) or entity_name not in entities_by_name:
        return VerifyResult(False, "UNKNOWN_ENTITY", None, f"Entity '{entity_name}' not in allowlist")

    ent = entities_by_name[entity_name]
    field_map = flatten_ir_fields(ent.get("fields", []))
    checked_entities = [entity_name]
    touches_sensitive = False

    # Optional cross-entity join (e.g., Encounter <-> Patient in HL7 FHIR R4)
    join_cfg = plan.get("join")
    if join_cfg is not None:
        if not isinstance(join_cfg, dict):
            return VerifyResult(False, "SYNTAX_ERROR", "INVALID_AST", "join must be an object")
        j_entity = join_cfg.get("entity")
        if not isinstance(j_entity, str) or j_entity not in entities_by_name:
            return VerifyResult(False, "UNKNOWN_ENTITY", None, f"Join entity '{j_entity}' not in allowlist")
        j_on = join_cfg.get("on")
        if not isinstance(j_on, dict) or not j_on.get("left") or not j_on.get("right"):
            return VerifyResult(False, "SYNTAX_ERROR", "INVALID_AST", "join.on requires left and right fields")
        j_fields = flatten_ir_fields(entities_by_name[j_entity].get("fields", []))
        if j_on["left"] not in field_map or j_on["right"] not in j_fields:
            return VerifyResult(False, "UNKNOWN_FIELD", None, "Join key not found in entities")
        # Expose joined fields as "<JoinEntity>.<field_path>"
        for k, v in j_fields.items():
            field_map[f"{j_entity}.{k}"] = v
        checked_entities.append(j_entity)

    def check_field(path: str) -> Optional[VerifyResult]:
        nonlocal touches_sensitive
        if path not in field_map:
            return VerifyResult(False, "UNKNOWN_FIELD", None, f"Field '{path}' not found in '{entity_name}'")
        meta = field_map[path]
        sens = meta.get("sensitivity", "restricted")
        if sens in RESTRICTED_SENSITIVITIES:
            touches_sensitive = True
            return VerifyResult(
                False,
                "CONSENT_REQUIRED" if sens in ("pii_direct", "phi_clinical") else "POLICY_DENIED",
                "RESTRICTED_FIELD",
                f"Field '{path}' has sensitivity '{sens}'",
            )
        return None

    # Validate filters
    for cond in plan.get("where", []) or []:
        if not isinstance(cond, dict) or cond.get("op") not in ALLOWED_OPS:
            return VerifyResult(False, "POLICY_DENIED", "INVALID_AST", "Invalid filter operator")
        err = check_field(str(cond.get("field", "")))
        if err:
            return err

    # Validate group_by
    group_by = plan.get("group_by", []) or []
    for g in group_by:
        err = check_field(str(g))
        if err:
            return err

    # Validate select / aggregates & build outputSchema
    selects = plan.get("select", []) or []
    aggs = plan.get("aggregates", []) or []
    if not selects and not aggs:
        return VerifyResult(False, "SYNTAX_ERROR", "INVALID_AST", "Plan must specify select or aggregates")

    output_schema: List[Dict[str, str]] = []
    for s in selects:
        fpath = s["field"] if isinstance(s, dict) else str(s)
        alias = (s.get("as") if isinstance(s, dict) else fpath.replace(".", "_")) or ""
        if not _IDENT_RE.match(alias):
            return VerifyResult(False, "POLICY_DENIED", "UNSAFE_ALIAS", f"Unsafe alias '{alias}'")
        err = check_field(fpath)
        if err:
            return err
        output_schema.append({"name": alias, "type": field_map[fpath].get("type", "utf8")})

    for a in aggs:
        if not isinstance(a, dict) or a.get("fn") not in ALLOWED_AGGS:
            return VerifyResult(False, "POLICY_DENIED", "DISALLOWED_FUNCTION", "Disallowed aggregate fn")
        alias = str(a.get("as", ""))
        if not _IDENT_RE.match(alias):
            return VerifyResult(False, "POLICY_DENIED", "UNSAFE_ALIAS", f"Unsafe aggregate alias '{alias}'")
        if a["fn"] != "count" or a.get("field"):
            err = check_field(str(a.get("field", "")))
            if err:
                return err
        output_schema.append({"name": alias, "type": "int64" if a["fn"] == "count" else "float64"})

    # Validate LIMIT
    lim = plan.get("limit")
    if not isinstance(lim, int):
        return VerifyResult(False, "POLICY_DENIED", "MISSING_LIMIT", f"Integer limit <= {max_limit} required")
    if lim < 1 or lim > max_limit:
        return VerifyResult(False, "POLICY_DENIED", "LIMIT_OUT_OF_BOUNDS", f"Limit {lim} out of bounds")

    return VerifyResult(
        valid=True,
        error_code=None,
        policy_reason=None,
        checked_entities=sorted(checked_entities),
        output_schema=output_schema,
        touches_sensitive=touches_sensitive,
    )


def _match_where(record: Dict[str, Any], conds: List[Dict[str, Any]]) -> bool:
    for c in conds:
        val = extract_path(record, c["field"])
        op = c["op"]
        target = c.get("value")
        if op == "eq" and val != target:
            return False
        elif op == "neq" and val == target:
            return False
        elif op == "gt" and not (val is not None and val > target):
            return False
        elif op == "gte" and not (val is not None and val >= target):
            return False
        elif op == "lt" and not (val is not None and val < target):
            return False
        elif op == "lte" and not (val is not None and val <= target):
            return False
        elif op == "in" and val not in (target or []):
            return False
    return True


def execute_ast_local(
    plan: Dict[str, Any],
    structure_ir: Dict[str, Any],
    records_by_entity: Dict[str, List[Dict[str, Any]]],
    results_dir: Path,
    title: str = "MSP Universal AST Result",
    max_limit: int = 500,
) -> Dict[str, Any]:
    vr = verify_ast_plan(plan, structure_ir, max_limit=max_limit)
    if not vr.valid:
        code = STRUCTURAL_ERROR_CODES.get(vr.error_code or "POLICY_DENIED", -32024)
        return validate_egress(
            "error",
            {
                "status": "error",
                "code": code,
                "errorCode": vr.error_code or "POLICY_DENIED",
                "policyReason": vr.policy_reason,
                "dataEgressBytes": 0,
            },
        )

    t0 = time.perf_counter()
    entity_name = plan["entity"]
    raw = records_by_entity.get(entity_name, [])

    # Optional cross-entity inner/left join executed strictly in local memory
    join_cfg = plan.get("join")
    if isinstance(join_cfg, dict):
        j_entity = join_cfg["entity"]
        l_key = join_cfg["on"]["left"]
        r_key = join_cfg["on"]["right"]
        r_index: Dict[Any, Dict[str, Any]] = {}
        for rr in records_by_entity.get(j_entity, []):
            kv = extract_path(rr, r_key)
            if kv is not None:
                r_index[kv] = rr
        joined: List[Dict[str, Any]] = []
        for lr in raw:
            lv = extract_path(lr, l_key)
            rr = r_index.get(lv)
            if rr is not None:
                merged = dict(lr)
                merged[j_entity] = rr
                joined.append(merged)
        raw = joined

    filtered = [r for r in raw if _match_where(r, plan.get("where", []) or [])]

    group_by = plan.get("group_by", []) or []
    selects = plan.get("select", []) or []
    aggs = plan.get("aggregates", []) or []
    out_rows: List[Dict[str, Any]] = []

    if group_by or aggs:
        buckets: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = defaultdict(list)
        for r in filtered:
            key = tuple(extract_path(r, g) for g in group_by)
            buckets[key].append(r)
        for key, grp in buckets.items():
            row: Dict[str, Any] = {}
            for idx, g in enumerate(group_by):
                alias = next(
                    (s["as"] for s in selects if isinstance(s, dict) and s["field"] == g and s.get("as")),
                    g.replace(".", "_"),
                )
                row[alias] = key[idx]
            for a in aggs:
                fn = a["fn"]
                alias = a["as"]
                if fn == "count":
                    row[alias] = len(grp)
                else:
                    vals = [float(extract_path(r, a["field"])) for r in grp if extract_path(r, a["field"]) is not None]
                    if not vals:
                        row[alias] = 0.0
                    elif fn == "sum":
                        row[alias] = round(sum(vals), 2)
                    elif fn == "avg":
                        row[alias] = round(sum(vals) / len(vals), 2)
                    elif fn == "min":
                        row[alias] = min(vals)
                    elif fn == "max":
                        row[alias] = max(vals)
            out_rows.append(row)
    else:
        for r in filtered:
            row = {}
            for s in selects:
                fpath = s["field"] if isinstance(s, dict) else str(s)
                alias = (s.get("as") if isinstance(s, dict) else fpath.replace(".", "_")) or fpath
                row[alias] = extract_path(r, fpath)
            out_rows.append(row)

    # Sort & limit
    order_by = plan.get("order_by")
    if isinstance(order_by, dict) and order_by.get("field"):
        of = order_by["field"]
        desc = str(order_by.get("dir", "asc")).lower() == "desc"
        out_rows.sort(key=lambda x: (x.get(of) is None, x.get(of)), reverse=desc)
    out_rows = out_rows[: plan["limit"]]

    exec_ms = (time.perf_counter() - t0) * 1000.0
    run_id = f"run_{uuid.uuid4()}"
    cols = [c["name"] for c in vr.output_schema]

    # Render strictly to local Human-UI HTML sink
    results_dir.mkdir(parents=True, exist_ok=True)
    ths = "".join(f"<th>{html.escape(c)}</th>" for c in cols)
    trs = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(r.get(c, '')))}</td>" for c in cols) + "</tr>"
        for r in out_rows
    )
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:system-ui,sans-serif;background:#faf8f2;color:#132018;margin:24px;}}
.badge{{display:inline-block;background:#e6f2ec;color:#1b5e46;padding:3px 10px;border-radius:99px;font-weight:700;font-size:12px;}}
table{{border-collapse:collapse;width:100%;margin-top:14px;background:#fff;border:1px solid #d9d3c3;}}
th,td{{padding:8px 10px;border-bottom:1px solid #ebe6d9;text-align:left;font-size:13px;}}th{{background:#1b5e46;color:#fff;}}</style>
</head><body>
<span class="badge">MSP Universal AST Local Sink &middot; 0 B sent to AI</span>
<h2>{html.escape(title)}</h2>
<p style="font-size:12px;color:#53665b;">Run: {run_id} &middot; {len(out_rows)} rows &middot; {exec_ms:.1f} ms (local only)</p>
<table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table></body></html>"""
    (results_dir / f"{run_id}.html").write_text(doc, encoding="utf-8")

    receipt = {
        "status": "ok",
        "runId": run_id,
        "resultHandle": f"local://results/{run_id}",
        "renderedTo": "local_html",
        "rowCountBucket": bucket_row_count(len(out_rows), touches_sensitive=vr.touches_sensitive),
        "executionBucket": bucket_exec_ms(exec_ms),
        "outputSchema": vr.output_schema,
        "dataEgressBytes": 0,
    }
    return validate_egress("plan/execute_local", receipt)
