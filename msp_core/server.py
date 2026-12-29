"""MSP v0.2.1 Stateless Runtime (MCP 2.0 Aligned) — N=1 Postgres Proof.

Implements:
- server/discover
- structure/list
- structure/describe (default-deny sensitivity + snapshot k-anonymous safeProfile)
- skills/list & skills/read
- plan/verify (static sqlglot AST allowlist, zero DB execution)
- plan/execute_local (read-only role, 5s timeout, local Human-UI sink, Zero-Data Receipt)
- Dual-bound MCP 2.0 tools/list & tools/call dispatcher
"""

from __future__ import annotations

import html
import json
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

import psycopg2
import yaml

from .egress_gate import (
    STRUCTURAL_ERROR_CODES,
    bucket_exec_ms,
    bucket_row_count,
    validate_egress,
    validate_safe_profile_values,
)
from .verifier import verify_sql_plan

PG_TO_ARROW_TYPE = {
    "integer": "int64",
    "bigint": "int64",
    "smallint": "int64",
    "numeric": "decimal",
    "double precision": "float64",
    "real": "float64",
    "text": "utf8",
    "character varying": "utf8",
    "boolean": "bool",
    "date": "date",
    "timestamp without time zone": "timestamp",
    "timestamp with time zone": "timestamp",
    "ARRAY": "array",
    "jsonb": "json_object",
    "json": "json_object",
}


class MSPServer:
    def __init__(
        self,
        policy_path: Path,
        db_dsn: str,
        skill_path: Optional[Path] = None,
        results_dir: Optional[Path] = None,
    ) -> None:
        self.policy = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
        self.db_dsn = db_dsn
        self.skill_path = skill_path
        self.results_dir = results_dir or Path("local_results")
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self._structure_cache: Optional[Dict[str, Any]] = None

    def _connect_readonly(self):
        conn = psycopg2.connect(self.db_dsn)
        conn.set_session(readonly=True, autocommit=False)
        return conn

    def discover(self) -> Dict[str, Any]:
        return {
            "mspVersion": "0.2.1",
            "mcpAlignment": "2026-07-28-stateless",
            "egressPolicy": "ZERO_DATA",
            "sources": [self.policy["sourceId"]],
            "skills": [self.policy["sourceId"]] if self.skill_path and self.skill_path.exists() else [],
            "extensions": ["skills"],
            "tools": [
                "msp_server_discover",
                "msp_structure_describe",
                "msp_skills_read",
                "msp_plan_verify",
                "msp_plan_execute_local",
            ],
            "dataEgressBytes": 0,
        }

    def describe_structure(self, force_refresh: bool = False) -> Dict[str, Any]:
        if self._structure_cache is not None and not force_refresh:
            return self._structure_cache

        allow_entities = self.policy.get("entities", {})
        k_default = int(self.policy.get("kThreshold", 20))
        entities_ir: List[Dict[str, Any]] = []

        conn = self._connect_readonly()
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '5000ms';")
                for ename, ecfg in allow_entities.items():
                    cur.execute(
                        """
                        SELECT column_name, data_type, is_nullable
                        FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = %s
                        ORDER BY ordinal_position
                        """,
                        (ename,),
                    )
                    cols = cur.fetchall()
                    cur.execute(f'SELECT count(*) FROM public."{ename}";')
                    rcnt = cur.fetchone()[0]

                    field_policies = ecfg.get("fields", {})
                    fields_ir: List[Dict[str, Any]] = []
                    for cname, dtype, nullable in cols:
                        fpol = field_policies.get(cname, {})
                        # Default-deny sensitivity!
                        sens = fpol.get("sensitivity", "restricted")
                        safe_profile = None
                        if sens == "public_meta" and fpol.get("profileEnum", False):
                            cur.execute(
                                f'SELECT "{cname}"::text, count(*) FROM public."{ename}" '
                                f'WHERE "{cname}" IS NOT NULL GROUP BY 1 HAVING count(*) >= %s '
                                f'ORDER BY count(*) DESC LIMIT 51;',
                                (k_default,),
                            )
                            rows = cur.fetchall()
                            if 0 < len(rows) <= 50:
                                vals = validate_safe_profile_values([r[0] for r in rows])
                                safe_profile = {
                                    "kind": "k_anonymous_enum",
                                    "kThreshold": k_default,
                                    "snapshotDate": date.today().isoformat(),
                                    "values": vals,
                                }
                        fields_ir.append(
                            {
                                "name": cname,
                                "type": PG_TO_ARROW_TYPE.get(dtype, "utf8"),
                                "nullable": nullable == "YES",
                                "sensitivity": sens,
                                "description": fpol.get("description", ""),
                                "safeProfile": safe_profile,
                            }
                        )

                    entities_ir.append(
                        {
                            "name": ename,
                            "kind": "table",
                            "description": ecfg.get("description", ""),
                            "rowCountBucket": bucket_row_count(rcnt),
                            "capabilities": {"filterable": True, "sortable": True},
                            "fields": fields_ir,
                        }
                    )
        finally:
            conn.close()

        ir = {
            "mspVersion": "0.2.1",
            "sourceId": self.policy["sourceId"],
            "sourceKind": "relational_sql",
            "dialect": "postgresql",
            "entities": entities_ir,
            "relations": self.policy.get("relations", []),
            "capabilities": {
                "planLanguages": ["sql_readonly"],
                "operators": ["filter", "aggregate", "join", "sort", "limit"],
                "renderTargets": ["local_html", "local_terminal"],
                "extensions": ["skills"],
                "localAiOperators": [],
            },
        }
        self._structure_cache = ir
        return ir

    def read_skill(self) -> Dict[str, Any]:
        text = self.skill_path.read_text(encoding="utf-8") if self.skill_path and self.skill_path.exists() else ""
        return {"sourceId": self.policy["sourceId"], "skillMarkdown": text, "dataEgressBytes": 0}

    def verify_plan(self, sql: str) -> Dict[str, Any]:
        ir = self.describe_structure()
        vr = verify_sql_plan(sql, ir, max_limit=int(self.policy.get("maxLimit", 500)))
        payload = {
            "valid": vr.valid,
            "errorCode": vr.error_code,
            "policyReason": vr.policy_reason,
            "checkedEntities": vr.checked_entities,
            "outputSchema": vr.output_schema if vr.valid else [],
            "dataEgressBytes": 0,
        }
        return validate_egress("plan/verify", payload)

    def _error_receipt(self, error_code: str, policy_reason: Optional[str] = None) -> Dict[str, Any]:
        code = STRUCTURAL_ERROR_CODES.get(error_code, -32028)
        return validate_egress(
            "error",
            {
                "status": "error",
                "code": code,
                "errorCode": error_code,
                "policyReason": policy_reason,
                "dataEgressBytes": 0,
            },
        )

    def _render_human_html(
        self,
        run_id: str,
        title: str,
        columns: List[str],
        rows: List[tuple],
        exec_ms: float,
    ) -> Path:
        out_path = self.results_dir / f"{run_id}.html"
        ths = "".join(f"<th>{html.escape(c)}</th>" for c in columns)
        trs = "".join(
            "<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in r) + "</tr>"
            for r in rows
        )
        doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body{{font-family:system-ui,sans-serif;background:#faf8f2;color:#132018;margin:24px;}}
.badge{{display:inline-block;background:#e6f2ec;color:#1b5e46;padding:3px 10px;border-radius:99px;font-weight:700;font-size:12px;}}
table{{border-collapse:collapse;width:100%;margin-top:14px;background:#fff;border:1px solid #d9d3c3;}}
th,td{{padding:8px 10px;border-bottom:1px solid #ebe6d9;text-align:left;font-size:13px;}}
th{{background:#1b5e46;color:#fff;}}
</style></head><body>
<span class="badge">MSP Local Human-UI Sink &middot; 0 B sent to AI</span>
<h2>{html.escape(title)}</h2>
<p style="font-size:12px;color:#53665b;">Run: {run_id} &middot; {len(rows)} rows &middot; {exec_ms:.1f} ms (local only)</p>
<table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>
</body></html>"""
        out_path.write_text(doc, encoding="utf-8")
        return out_path

    def execute_local(
        self,
        sql: str,
        title: str = "MSP Local Query Result",
        render_target: str = "local_html",
    ) -> Dict[str, Any]:
        ir = self.describe_structure()
        vr = verify_sql_plan(sql, ir, max_limit=int(self.policy.get("maxLimit", 500)))
        if not vr.valid:
            return self._error_receipt(vr.error_code or "POLICY_DENIED", vr.policy_reason)

        run_id = f"run_{uuid.uuid4()}"
        t0 = time.perf_counter()
        conn = self._connect_readonly()
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '5000ms';")
                cur.execute(sql)
                rows = cur.fetchall()
                colnames = [d[0] for d in cur.description]
        except psycopg2.errors.QueryCanceled:
            return self._error_receipt("TIMEOUT")
        except psycopg2.errors.UndefinedColumn:
            return self._error_receipt("UNKNOWN_FIELD")
        except psycopg2.errors.UndefinedTable:
            return self._error_receipt("UNKNOWN_ENTITY")
        except psycopg2.errors.InvalidTextRepresentation:
            return self._error_receipt("TYPE_MISMATCH")
        except Exception:
            # NEVER forward raw DB exception text (error-channel oracle guard)
            return self._error_receipt("RUNTIME_ERROR")
        finally:
            conn.close()

        exec_ms = (time.perf_counter() - t0) * 1000.0
        # Render strictly inside local boundary to Human UI sink
        self._render_human_html(run_id, title, colnames, rows, exec_ms)

        receipt = {
            "status": "ok",
            "runId": run_id,
            "resultHandle": f"local://results/{run_id}",
            "renderedTo": render_target if render_target in ("human_ui", "local_terminal", "local_html") else "local_html",
            "rowCountBucket": bucket_row_count(len(rows), touches_sensitive=vr.touches_sensitive),
            "executionBucket": bucket_exec_ms(exec_ms),
            "outputSchema": vr.output_schema,
            "dataEgressBytes": 0,
        }
        return validate_egress("plan/execute_local", receipt)
