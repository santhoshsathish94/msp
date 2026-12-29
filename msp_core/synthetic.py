"""MSP v0.2.1 Synthetic Mirror (`structure/sample_synthetic`) & Zero-Data Health Profiles.

Enables AI agents to BUILD and TEST full real-world applications without ever
seeing a single real production row:
1. `generate_synthetic_fixture(structure_ir)`: deterministically synthesizes
   realistic fake rows matching exact types, nested FHIR `children`, `safeProfile`
   enums, and foreign-key `relations` — 100% synthetic (`dataEgressBytes: 0`).
2. `compute_health_profile(values)`: emits coarse Zero-Data quality signals
   (`nullRateBucket`, `hasDuplicates`, `formatPattern`) so AI handles dirty
   production NULLs/duplicates without seeing raw values.
"""

from __future__ import annotations

import random
import re
from typing import Any, Dict, List, Optional

_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_DMY_RE = re.compile(r"^\d{2}-\d{2}-\d{4}$")


def compute_health_profile(values: List[Any], field_type: str = "utf8") -> Dict[str, Any]:
    """Compute coarse Zero-Data data-quality signals (never leaks raw values)."""
    total = len(values)
    if total == 0:
        return {"nullRateBucket": "0%", "hasDuplicates": False, "formatPattern": None}
    nulls = sum(1 for v in values if v is None or v == "")
    null_pct = (nulls / total) * 100.0
    if null_pct == 0:
        nb = "0%"
    elif null_pct < 5:
        nb = "<5%"
    elif null_pct <= 25:
        nb = "5-25%"
    else:
        nb = ">25%"

    non_null = [v for v in values if v is not None and v != ""]
    has_dups = len(set(str(v) for v in non_null)) < len(non_null)

    fmt: Optional[str] = None
    if field_type in ("utf8", "date", "timestamp") and non_null:
        sample = [str(v) for v in non_null[:50]]
        if all(_DATE_ISO_RE.match(s) for s in sample):
            fmt = "YYYY-MM-DD"
        elif all(_DATE_DMY_RE.match(s) for s in sample):
            fmt = "DD-MM-YYYY"

    return {"nullRateBucket": nb, "hasDuplicates": has_dups, "formatPattern": fmt}


def _synth_value(field: Dict[str, Any], row_idx: int, rng: random.Random) -> Any:
    if field.get("children"):
        return {c["name"]: _synth_value(c, row_idx, rng) for c in field["children"]}

    sens = field.get("sensitivity", "restricted")
    ftype = field.get("type", "utf8")
    sp = field.get("safeProfile")
    if isinstance(sp, dict) and sp.get("values"):
        vals = sp["values"]
        return vals[row_idx % len(vals)]

    if ftype in ("dicom_image", "image_file", "pdf_scan"):
        return f"synthetic://scans/scan_{row_idx + 1:03d}.png"
    if sens in ("pii_direct", "phi_clinical", "financial_secret"):
        return f"SYNTH_{sens.upper()}_{row_idx + 1}"
    fname = field["name"].lower()
    if ftype == "array":
        return [f"synth_tag_{(row_idx % 3) + 1}"]
    if "lat" in fname and ftype in ("float64", "decimal"):
        return round(10.0 + rng.uniform(0.0, 3.0), 4)
    if "lon" in fname and ftype in ("float64", "decimal"):
        return round(77.0 + rng.uniform(0.0, 3.0), 4)
    if fname == "year" and ftype == "int64":
        return 2024 + (row_idx % 3)
    if fname == "quarter" and ftype == "int64":
        return (row_idx % 4) + 1
    if ftype == "int64":
        return (row_idx + 1) * 10
    if ftype in ("float64", "decimal"):
        return round(100.0 + rng.uniform(5.0, 500.0), 2)
    if ftype == "bool":
        return (row_idx % 2) == 0
    if ftype == "date":
        return f"2026-01-{(row_idx % 28) + 1:02d}"
    return f"synth_{field['name']}_{row_idx + 1}"


def generate_synthetic_fixture(
    structure_ir: Dict[str, Any],
    rows_per_entity: int = 12,
    seed: int = 42,
) -> Dict[str, Any]:
    """Generate 100% synthetic test fixtures strictly from Structure IR (0 real rows)."""
    n = max(1, min(int(rows_per_entity), 50))
    rng = random.Random(seed)
    entities = structure_ir.get("entities", [])
    datasets: Dict[str, List[Dict[str, Any]]] = {}

    for ent in entities:
        ename = ent["name"]
        rows: List[Dict[str, Any]] = []
        for i in range(n):
            row = {f["name"]: _synth_value(f, i, rng) for f in ent.get("fields", [])}
            rows.append(row)
        datasets[ename] = rows

    # Wire foreign-key relations so joins succeed on synthetic fixtures!
    for rel in structure_ir.get("relations", []):
        from_spec = (rel.get("from") or [None])[0]
        to_spec = (rel.get("to") or [None])[0]
        if not from_spec or not to_spec or "." not in from_spec or "." not in to_spec:
            continue
        f_ent, f_col = from_spec.split(".", 1)
        t_ent, t_col = to_spec.split(".", 1)
        if f_ent in datasets and t_ent in datasets and "." not in f_col and "." not in t_col:
            target_vals = [r.get(t_col) for r in datasets[t_ent] if t_col in r]
            if target_vals:
                for idx, row in enumerate(datasets[f_ent]):
                    if f_col in row:
                        row[f_col] = target_vals[idx % len(target_vals)]

    return {
        "mspVersion": structure_ir.get("mspVersion", "0.2.1"),
        "sourceId": structure_ir.get("sourceId", "unknown"),
        "syntheticOnly": True,
        "rowsPerEntity": n,
        "datasets": datasets,
        "dataEgressBytes": 0,
    }
