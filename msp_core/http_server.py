"""MSP v0.2.1 Stateless Streamable HTTP Server (MCP 2.0 `2026-07-28` Aligned).

Endpoints:
- POST /msp            : Stateless JSON-RPC 2.0 (canonical MSP + dual-bound MCP 2.0 tools/list & tools/call,
                         Tasks extension, MRTR URL-Mode Elicitation, Hybrid On-Prem Local AI Operator,
                         optional OAuth 2.1 + RFC 8707 Resource Indicator Bearer check)
- GET  /results/<run>  : Local-only Human-UI HTML sink (real results rendered directly to the human)
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .audit import AuditLogger
from .egress_gate import UUID_RUN_RE, validate_egress
from .local_ai_operator import make_local_vlm_openai_compat_fn, run_local_ai_operator, run_local_vlm_operator
from .synthetic import generate_synthetic_fixture

_RUN_RE = re.compile(UUID_RUN_RE)


class MSPRouter:
    """Stateless multi-adapter MSP & MCP 2.0 JSON-RPC 2.0 dispatcher."""

    def __init__(
        self,
        adapters: Dict[str, Any],
        results_dir: Path,
        token_validator: Optional[Callable[[str], Any]] = None,
        oauth_metadata: Optional[Dict[str, Any]] = None,
        audit_logger: Optional[AuditLogger] = None,
    ) -> None:
        self.adapters = adapters
        self.results_dir = results_dir
        self.token_validator = token_validator
        self.oauth_metadata = oauth_metadata
        self.audit_logger = audit_logger
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._tasks_lock = threading.Lock()
        self._approved_consents: Dict[str, str] = {}
        self._run_owners: Dict[str, str] = {}

    def _audit(
        self,
        actor: str,
        method: str,
        source_id: Optional[str],
        outcome: str,
        run_id: Optional[str] = None,
        error_code: Optional[str] = None,
        policy_reason: Optional[str] = None,
    ) -> None:
        if self.audit_logger is not None:
            self.audit_logger.record(
                actor=actor,
                method=method,
                source_id=source_id,
                outcome=outcome,
                run_id=run_id,
                error_code=error_code,
                policy_reason=policy_reason,
                data_egress_bytes=0,
            )

    def register_run_owner(self, run_id: str, actor: str) -> None:
        with self._tasks_lock:
            self._run_owners[run_id] = actor

    def can_view_run(self, run_id: str, actor: Optional[str]) -> bool:
        with self._tasks_lock:
            owner = self._run_owners.get(run_id)
        if owner is None:
            return True
        return actor == owner

    def approve_consent_locally(self, consent_token: str, scope: str = "dpdp_phi_local_only") -> None:
        """Simulates out-of-band Human DPDP/ABDM approval inside the hospital boundary."""
        self._approved_consents[consent_token] = scope

    def _mcp_tools_list(self) -> Dict[str, Any]:
        return {
            "tools": [
                {"name": "msp_server_discover", "description": "Stateless MSP capability manifest (0 B data egress)"},
                {"name": "msp_structure_list", "description": "List allowlisted data sources across SQL, FHIR, and CSV"},
                {"name": "msp_structure_describe", "description": "Export Universal Structure IR (zero rows, default-deny sensitivity)"},
                {"name": "msp_structure_sample_synthetic", "description": "Generate 100% synthetic test fixtures from Structure IR (0 real rows)"},
                {"name": "msp_plan_verify", "description": "Static AST + policy verification (zero execution)"},
                {"name": "msp_plan_execute_local", "description": "Execute locally (sync or async task) -> Human-UI sink -> Zero-Data Receipt"},
                {"name": "msp_tasks_status", "description": "Poll async task progress (0 B data egress)"},
                {"name": "msp_tasks_cancel", "description": "Cancel async task"},
                {"name": "msp_local_ai_execute", "description": "Run consent-gated on-prem local model operator on unstructured PHI -> Human-UI sink -> 0 B Receipt"},
                {"name": "msp_local_vlm_execute", "description": "Run consent-gated on-prem GPU Vision model on medical scans/X-rays -> Human-UI sink -> 0 B Receipt"},
            ]
        }

    def _make_elicitation(self, scope: str = "dpdp_phi_local_only") -> Dict[str, Any]:
        token = str(uuid.uuid4())
        payload = {
            "status": "input_required",
            "elicitationMode": "url",
            "consentUrl": f"local://consent/dpdp/{token}",
            "consentScope": scope,
            "errorCode": "CONSENT_REQUIRED",
            "dataEgressBytes": 0,
        }
        return validate_egress("elicitation", payload)

    def handle_rpc(self, req: Dict[str, Any], actor: str = "anonymous") -> Dict[str, Any]:
        rpc_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        meta = params.get("_meta") or req.get("_meta") or {}

        # MCP 2.0 stateless policy check
        if meta.get("egressPolicy") and meta["egressPolicy"] != "ZERO_DATA":
            self._audit(actor, method, params.get("sourceId"), "denied", error_code="POLICY_DENIED")
            return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32024, "message": "POLICY_DENIED"}}

        # Dual-bound MCP 2.0 tools/list & tools/call
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": self._mcp_tools_list()}
        if method == "tools/call":
            tname = params.get("name", "")
            args = params.get("arguments") or {}
            alias_map = {
                "msp_server_discover": "server/discover",
                "msp_structure_list": "structure/list",
                "msp_structure_describe": "structure/describe",
                "msp_structure_sample_synthetic": "structure/sample_synthetic",
                "msp_plan_verify": "plan/verify",
                "msp_plan_execute_local": "plan/execute_local",
                "msp_tasks_status": "tasks/status",
                "msp_tasks_cancel": "tasks/cancel",
                "msp_local_ai_execute": "local_ai/execute",
                "msp_local_vlm_execute": "local_vlm/execute",
            }
            if tname not in alias_map:
                return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": "UNKNOWN_TOOL"}}
            sub = self.handle_rpc({"jsonrpc": "2.0", "id": rpc_id, "method": alias_map[tname], "params": args}, actor=actor)
            if "result" in sub:
                return {"jsonrpc": "2.0", "id": rpc_id, "result": {"structuredContent": sub["result"]}}
            return sub

        if method == "server/discover":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "mspVersion": "0.2.1",
                    "mcpAlignment": "2026-07-28-stateless",
                    "egressPolicy": "ZERO_DATA",
                    "extensions": ["skills", "tasks", "elicitation", "local_ai_operators"],
                    "sources": sorted(self.adapters.keys()),
                    "dataEgressBytes": 0,
                },
            }

        if method == "structure/list":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "sources": [
                        {"sourceId": sid, "sourceKind": ad.describe_structure()["sourceKind"]}
                        for sid, ad in sorted(self.adapters.items())
                    ],
                    "dataEgressBytes": 0,
                },
            }

        # MCP 2.0 Tasks extension (stateless polling & cancellation)
        if method == "tasks/status":
            tid = str(params.get("taskId", ""))
            with self._tasks_lock:
                st = self._tasks.get(tid)
            if not st:
                return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32021, "message": "UNKNOWN_TASK"}}
            return {"jsonrpc": "2.0", "id": rpc_id, "result": validate_egress("tasks/status", dict(st))}

        if method == "tasks/cancel":
            tid = str(params.get("taskId", ""))
            with self._tasks_lock:
                st = self._tasks.get(tid)
                if not st:
                    return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32021, "message": "UNKNOWN_TASK"}}
                if st["state"] in ("queued", "running"):
                    st["state"] = "cancelled"
                    st["receipt"] = None
                out = dict(st)
            return {"jsonrpc": "2.0", "id": rpc_id, "result": validate_egress("tasks/status", out)}

        sid = params.get("sourceId")
        adapter = self.adapters.get(sid)
        if adapter is None:
            return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32021, "message": "UNKNOWN_ENTITY"}}

        if method == "structure/describe":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": adapter.describe_structure()}

        if method == "structure/sample_synthetic":
            rows_n = int(params.get("rowsPerEntity", 12))
            fixture = generate_synthetic_fixture(adapter.describe_structure(), rows_per_entity=rows_n)
            self._audit(actor, method, sid, "ok")
            return {"jsonrpc": "2.0", "id": rpc_id, "result": fixture}

        if method == "plan/verify":
            plan = params.get("query") if "query" in params else params.get("plan")
            vr = adapter.verify_plan(plan)
            self._audit(actor, method, sid, "ok" if vr["valid"] else "denied", error_code=vr["errorCode"], policy_reason=vr["policyReason"])
            return {"jsonrpc": "2.0", "id": rpc_id, "result": vr}

        if method == "plan/execute_local":
            plan = params.get("query") if "query" in params else params.get("plan")
            title = str(params.get("title", "MSP Local Result"))[:120]
            # Check if consent elicitation is triggered (MRTR URL Mode)
            vr = adapter.verify_plan(plan)
            if not vr["valid"] and vr["errorCode"] == "CONSENT_REQUIRED" and params.get("elicitOnConsent", False):
                self._audit(actor, method, sid, "elicitation", error_code="CONSENT_REQUIRED", policy_reason="RESTRICTED_FIELD")
                return {"jsonrpc": "2.0", "id": rpc_id, "result": self._make_elicitation("dpdp_pii_local_only")}

            if params.get("async", False):
                if not vr["valid"]:
                    res = adapter.execute_local(plan, title=title)
                    self._audit(actor, method, sid, "denied", error_code=res.get("errorCode"), policy_reason=res.get("policyReason"))
                    return {"jsonrpc": "2.0", "id": rpc_id, "result": res}
                tid = f"task_{uuid.uuid4()}"
                init_state = {
                    "taskId": tid,
                    "state": "queued",
                    "progressBucket": "0%",
                    "receipt": None,
                    "dataEgressBytes": 0,
                }
                with self._tasks_lock:
                    self._tasks[tid] = dict(init_state)

                def _worker() -> None:
                    with self._tasks_lock:
                        if self._tasks[tid]["state"] == "cancelled":
                            return
                        self._tasks[tid]["state"] = "running"
                        self._tasks[tid]["progressBucket"] = "50%"
                    res = adapter.execute_local(plan, title=title)
                    if res.get("status") == "ok":
                        self.register_run_owner(res["runId"], actor)
                    self._audit(actor, method, sid, res.get("status", "error"), run_id=res.get("runId"), error_code=res.get("errorCode"))
                    with self._tasks_lock:
                        if self._tasks[tid]["state"] == "cancelled":
                            return
                        self._tasks[tid]["state"] = "completed" if res.get("status") == "ok" else "failed"
                        self._tasks[tid]["progressBucket"] = "100%"
                        self._tasks[tid]["receipt"] = res if res.get("status") == "ok" else None

                threading.Thread(target=_worker, daemon=True).start()
                return {"jsonrpc": "2.0", "id": rpc_id, "result": validate_egress("tasks/status", init_state)}

            res = adapter.execute_local(plan, title=title)
            if res.get("status") == "ok":
                self.register_run_owner(res["runId"], actor)
            self._audit(actor, method, sid, res.get("status", "error"), run_id=res.get("runId"), error_code=res.get("errorCode"), policy_reason=res.get("policyReason"))
            return {"jsonrpc": "2.0", "id": rpc_id, "result": res}

        # Hybrid On-Prem Local AI Operator for unstructured PHI (requires out-of-band DPDP consent)
        if method == "local_ai/execute":
            consent_token = str(params.get("consentToken", ""))
            if not consent_token or self._approved_consents.get(consent_token) != "dpdp_phi_local_only":
                self._audit(actor, method, sid, "elicitation", error_code="CONSENT_REQUIRED")
                return {"jsonrpc": "2.0", "id": rpc_id, "result": self._make_elicitation("dpdp_phi_local_only")}
            entity = str(params.get("entity", ""))
            text_field = str(params.get("textField", ""))
            group_field = str(params.get("groupField", ""))
            title = str(params.get("title", "On-Prem Local AI Clinical Tagger"))[:120]
            records = getattr(adapter, "records", {}).get(entity)
            if records is None:
                return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32021, "message": "UNKNOWN_ENTITY"}}
            receipt = run_local_ai_operator(
                records=records,
                text_field=text_field,
                group_field=group_field,
                results_dir=self.results_dir,
                title=title,
                limit=int(params.get("limit", 120)),
            )
            self.register_run_owner(receipt["runId"], actor)
            self._audit(actor, method, sid, "ok", run_id=receipt["runId"])
            return {"jsonrpc": "2.0", "id": rpc_id, "result": receipt}

        # Hybrid On-Prem GPU Vision Operator for medical scans/X-rays/PDFs (DPDP consent gated)
        if method == "local_vlm/execute":
            consent_token = str(params.get("consentToken", ""))
            if not consent_token or self._approved_consents.get(consent_token) != "dpdp_phi_local_only":
                self._audit(actor, method, sid, "elicitation", error_code="CONSENT_REQUIRED")
                return {"jsonrpc": "2.0", "id": rpc_id, "result": self._make_elicitation("dpdp_phi_local_only")}
            entity = str(params.get("entity", ""))
            img_field = str(params.get("imageField", ""))
            group_field = str(params.get("groupField", ""))
            vlm_url = str(params.get("localVlmUrl", ""))
            vlm_model = str(params.get("localVlmModel", "qwen2.5-vl"))
            title = str(params.get("title", "On-Prem GPU Scan Triage"))[:120]
            records = getattr(adapter, "records", {}).get(entity)
            if records is None:
                return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32021, "message": "UNKNOWN_ENTITY"}}
            vlm_fn = make_local_vlm_openai_compat_fn(vlm_url, vlm_model)
            receipt = run_local_vlm_operator(
                records=records,
                image_path_field=img_field,
                group_field=group_field,
                results_dir=self.results_dir,
                vlm_fn=vlm_fn,
                title=title,
                limit=int(params.get("limit", 20)),
            )
            self.register_run_owner(receipt["runId"], actor)
            self._audit(actor, method, sid, "ok", run_id=receipt["runId"])
            return {"jsonrpc": "2.0", "id": rpc_id, "result": receipt}

        return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": "METHOD_NOT_FOUND"}}


def start_http_server(router: MSPRouter, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _authenticate(self) -> tuple[bool, str]:
            """Authenticate Bearer token; returns (ok, actor_sub)."""
            if router.token_validator is None:
                return True, "local_human"
            auth = self.headers.get("Authorization", "")
            token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
            if not token:
                return False, ""
            res = router.token_validator(token)
            if isinstance(res, dict):
                return True, str(res.get("sub") or "authenticated_user")
            if res is True:
                return True, "authenticated_user"
            return False, ""

        def do_POST(self) -> None:
            if self.path != "/msp":
                self.send_response(404)
                self.end_headers()
                return
            ok, actor = self._authenticate()
            if not ok:
                self.send_response(401)
                self.send_header(
                    "WWW-Authenticate",
                    'Bearer resource_metadata="https://localhost/.well-known/oauth-protected-resource"',
                )
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            try:
                req = json.loads(raw.decode("utf-8"))
            except Exception:
                self.send_response(400)
                self.end_headers()
                return
            resp = router.handle_rpc(req, actor=actor)
            body = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/.well-known/oauth-protected-resource" and router.oauth_metadata is not None:
                body = json.dumps(router.oauth_metadata).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/results/"):
                run_id = self.path.split("/results/", 1)[1].split("?", 1)[0].removesuffix(".html")
                if not _RUN_RE.match(run_id):
                    self.send_response(400)
                    self.end_headers()
                    return
                if router.token_validator is not None:
                    ok, actor = self._authenticate()
                    if not ok:
                        self.send_response(401)
                        self.end_headers()
                        return
                    if not router.can_view_run(run_id, actor):
                        self.send_response(403)
                        self.end_headers()
                        return
                fpath = router.results_dir / f"{run_id}.html"
                if not fpath.exists():
                    self.send_response(404)
                    self.end_headers()
                    return
                body = fpath.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    return ThreadingHTTPServer((host, port), Handler)
