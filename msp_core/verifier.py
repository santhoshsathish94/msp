"""MSP v0.2.1 Static SQL AST Allowlist Verifier (sqlglot).

Never uses regex denylists. Parses PostgreSQL SQL into an AST and enforces:
1. Single SELECT statement only (no DDL/DML/COPY/CALL/SET/EXPLAIN/multi-stmt).
2. No WITH RECURSIVE (DoS guard) and no SELECT * (explicit columns only).
3. Every referenced table must be in the catalog allowlist (blocks pg_stats,
   pg_stat_activity, pg_catalog, information_schema, etc.).
4. Every referenced column must exist in the allowlisted entity.
5. Restricted / pii_direct / phi_clinical / financial_secret columns are blocked
   from WHERE / HAVING / CASE / filter predicates (blind-oracle guard) and from
   unconsented projection.
6. Every function call must be in the explicit scalar/aggregate/math allowlist
   (blocks pg_sleep, dblink, pg_read_file, lo_import, current_setting, etc.).
7. Every output column name/alias must match ^[a-z_][a-z0-9_]{0,63}$.
8. LIMIT must be present and <= max_limit (default 500).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

import sqlglot
from sqlglot import exp

from .egress_gate import SAFE_IDENT_RE

ALLOWED_FUNCTIONS: Set[str] = {
    "count", "sum", "avg", "min", "max",
    "round", "abs", "ceil", "floor", "coalesce", "nullif",
    "lower", "upper", "trim", "length",
    "sin", "cos", "asin", "acos", "sqrt", "radians", "power",
    "array_length", "cardinality",
}

RESTRICTED_SENSITIVITIES: Set[str] = {
    "restricted", "pii_direct", "phi_clinical", "financial_secret",
}

_IDENT_RE = re.compile(SAFE_IDENT_RE)


@dataclass
class VerifyResult:
    valid: bool
    error_code: Optional[str] = None
    policy_reason: Optional[str] = None
    reason_internal: str = ""
    checked_entities: List[str] = field(default_factory=list)
    output_schema: List[Dict[str, str]] = field(default_factory=list)
    touches_sensitive: bool = False


def verify_sql_plan(
    sql: str,
    structure_ir: Dict[str, Any],
    max_limit: int = 500,
) -> VerifyResult:
    if not sql or not isinstance(sql, str) or len(sql) > 8000:
        return VerifyResult(False, "SYNTAX_ERROR", None, "Empty or oversized SQL")

    try:
        statements = sqlglot.parse(sql, read="postgres")
    except Exception as exc:
        return VerifyResult(False, "SYNTAX_ERROR", None, f"Parse failed: {exc}")

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return VerifyResult(False, "POLICY_DENIED", "MULTI_STATEMENT", "Only a single SELECT statement is allowed")

    root = statements[0]
    if not isinstance(root, exp.Select):
        return VerifyResult(False, "POLICY_DENIED", "NON_SELECT", f"Top-level statement {type(root).__name__} denied")

    # Block WITH RECURSIVE
    for cte_with in root.find_all(exp.With):
        if cte_with.args.get("recursive"):
            return VerifyResult(False, "POLICY_DENIED", "RECURSIVE_CTE", "WITH RECURSIVE denied")

    # Collect CTE names so they aren't flagged as unknown tables
    cte_names: Set[str] = set()
    for cte in root.find_all(exp.CTE):
        if cte.alias:
            cte_names.add(cte.alias.lower())

    # Build entity -> field -> metadata lookup from Structure IR
    entities_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for ent in structure_ir.get("entities", []):
        ename = ent["name"].lower()
        entities_map[ename] = {f["name"].lower(): f for f in ent.get("fields", [])}

    # Block SELECT *
    if list(root.find_all(exp.Star)):
        # Allow COUNT(*) only
        for star in root.find_all(exp.Star):
            if not isinstance(star.parent, exp.Count):
                return VerifyResult(False, "POLICY_DENIED", "SELECT_STAR", "SELECT * is not permitted; name columns explicitly")

    # Validate tables & build alias -> entity map
    alias_to_entity: Dict[str, str] = {}
    checked_entities: Set[str] = set()
    for tbl in root.find_all(exp.Table):
        schema_name = (tbl.db or "").lower()
        table_name = (tbl.name or "").lower()
        if schema_name and schema_name not in ("public", ""):
            return VerifyResult(False, "POLICY_DENIED", "SYSTEM_CATALOG", f"Non-public schema '{schema_name}' denied")
        if table_name in cte_names:
            alias_to_entity[(tbl.alias or table_name).lower()] = "__cte__"
            continue
        if table_name not in entities_map:
            if table_name.startswith("pg_") or table_name in ("information_schema",):
                return VerifyResult(False, "POLICY_DENIED", "SYSTEM_CATALOG", f"System catalog '{table_name}' denied")
            return VerifyResult(False, "UNKNOWN_ENTITY", None, f"Entity '{table_name}' not in allowlist")
        checked_entities.add(table_name)
        alias_to_entity[(tbl.alias or table_name).lower()] = table_name
        alias_to_entity[table_name] = table_name

    if not checked_entities:
        return VerifyResult(False, "POLICY_DENIED", "SYSTEM_CATALOG", "Query must reference at least one allowlisted entity")

    # Validate functions against strict allowlist (skip logical/comparison/conditional operators)
    for fn in root.find_all(exp.Func):
        if isinstance(fn, (exp.Binary, exp.Unary, exp.Connector, exp.Predicate, exp.Case, exp.If)):
            continue
        fname = (fn.sql_name() or "").lower()
        if isinstance(fn, exp.Anonymous):
            fname = (fn.name or "").lower()
        if fname and fname not in ALLOWED_FUNCTIONS:
            return VerifyResult(False, "POLICY_DENIED", "DISALLOWED_FUNCTION", f"Function '{fname}' not in allowlist")

    # Helper to resolve column metadata
    def resolve_col(col: exp.Column) -> Optional[Dict[str, Any]]:
        cname = (col.name or "").lower()
        tref = (col.table or "").lower()
        if tref:
            ent = alias_to_entity.get(tref)
            if ent == "__cte__":
                return {"name": cname, "type": "utf8", "sensitivity": "public_meta"}
            if not ent or ent not in entities_map:
                return None
            return entities_map[ent].get(cname)
        matches = [entities_map[e][cname] for e in checked_entities if cname in entities_map[e]]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            return matches[0]
        return None

    # Validate every column reference + sensitivity guard
    touches_sensitive = False
    for col in root.find_all(exp.Column):
        meta = resolve_col(col)
        if meta is None:
            # Could be an alias in ORDER BY / GROUP BY referencing a projection alias
            proj_aliases = {e.alias.lower() for e in root.expressions if e.alias}
            if (col.name or "").lower() in proj_aliases and not col.table:
                continue
            return VerifyResult(False, "UNKNOWN_FIELD", None, f"Unknown column '{col.sql()}'")

        sens = meta.get("sensitivity", "restricted")
        if sens in RESTRICTED_SENSITIVITIES:
            touches_sensitive = True
            return VerifyResult(
                False,
                "CONSENT_REQUIRED" if sens in ("pii_direct", "phi_clinical") else "POLICY_DENIED",
                "RESTRICTED_FIELD",
                f"Column '{col.sql()}' has sensitivity '{sens}' (blocked without consent)",
            )

    # Validate LIMIT <= max_limit
    limit_node = root.args.get("limit")
    if limit_node is None:
        return VerifyResult(False, "POLICY_DENIED", "MISSING_LIMIT", f"Explicit LIMIT <= {max_limit} is required")
    try:
        lim_val = int(limit_node.expression.name)
    except Exception:
        return VerifyResult(False, "POLICY_DENIED", "LIMIT_OUT_OF_BOUNDS", "LIMIT must be a static integer literal")
    if lim_val < 1 or lim_val > max_limit:
        return VerifyResult(False, "POLICY_DENIED", "LIMIT_OUT_OF_BOUNDS", f"LIMIT {lim_val} out of bounds [1..{max_limit}]")

    # Validate output projection names against ^[a-z_][a-z0-9_]{0,63}$ & unwrap exp.Alias for exact types
    output_schema: List[Dict[str, str]] = []
    for proj in root.expressions:
        alias = (proj.alias or "").lower()
        inner = proj.this if isinstance(proj, exp.Alias) else proj
        if not alias and isinstance(inner, exp.Column):
            alias = (inner.name or "").lower()
        if not alias or not _IDENT_RE.match(alias):
            return VerifyResult(
                False,
                "POLICY_DENIED",
                "UNSAFE_ALIAS",
                f"Output column '{proj.sql()}' must have a safe snake_case alias matching {SAFE_IDENT_RE}",
            )
        col_type = "utf8"
        if isinstance(inner, exp.Column):
            meta = resolve_col(inner)
            if meta:
                col_type = meta.get("type", "utf8")
        elif isinstance(inner, exp.Count):
            col_type = "int64"
        elif isinstance(inner, (exp.Sum, exp.Avg, exp.Round)):
            col_type = "float64"
        elif isinstance(inner, (exp.Max, exp.Min)) and isinstance(inner.this, exp.Column):
            meta = resolve_col(inner.this)
            if meta:
                col_type = meta.get("type", "utf8")
        output_schema.append({"name": alias, "type": col_type})

    return VerifyResult(
        valid=True,
        error_code=None,
        checked_entities=sorted(checked_entities),
        output_schema=output_schema,
        touches_sensitive=touches_sensitive,
    )
