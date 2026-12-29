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

from .egress_gate import UUID_RUN_RE, validate_egress
from .local_ai_operator import run_local_ai_operator

_RUN_RE = re.compile(UUID_RUN_RE)


class MSPRouter:
    """Stateless multi-adapter MSP & MCP 2.0 JSON-RPC 2.0 dispatcher."""

    def __init__(
        self,
        adapters: Dict[str, Any],
        results_dir: Path,
        token_validator: Optional[Callable[[str], bool]] = None,
        oauth_metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.adapters = adapters
        self.results_dir = results_dir
        self.token_validator = token_validator
        self.oauth_metadata = oauth_metadata
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._tasks_lock = threading.Lock()
        self._approved_consents: Dict[str, str] = {}

    def approve_consent_locally(self, consent_token: str, scope: str = "dpdp_phi_local_only") -> None:
        """Simulates out-of-band Human DPDP/ABDM approval inside the hospital boundary."""
        self._approved_consents[consent_token] = scope

    def _mcp_tools_list(self) -> Dict[str, Any]:
        return {
            "tools": [
                {"name": "msp_server_discover", "description": "Stateless MSP capability manifest (0 B data egress)"},
                {"name": "msp_structure_list", "description": "List allowlisted data sources across SQL, FHIR, and CSV"},
                {"name": "msp_structure_describe", "description": "Export Universal Structure IR (zero rows, default-deny sensitivity)"},
                {"name": "msp_plan_verify", "description": "Static AST + policy verification (zero execution)"},
                {"name": "msp_plan_execute_local", "description": "Execute locally (sync or async task) -> Human-UI sink -> Zero-Data Receipt"},
                {"name": "msp_tasks_status", "description": "Poll async task progress (0 B data egress)"},
                {"name": "msp_tasks_cancel", "description": "Cancel async task"},
                {"name": "msp_local_ai_execute", "description": "Run consent-gated on-prem local model operator on unstructured PHI -> Human-UI sink -> 0 B Receipt"},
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

    def handle_rpc(self, req: Dict[str, Any]) -> Dict[str, Any]:
        rpc_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        meta = params.get("_meta") or req.get("_meta") or {}

        # MCP 2.0 stateless policy check
        if meta.get("egressPolicy") and meta["egressPolicy"] != "ZERO_DATA":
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
                "msp_plan_verify": "plan/verify",
                "msp_plan_execute_local": "plan/execute_local",
                "msp_tasks_status": "tasks/status",
                "msp_tasks_cancel": "tasks/cancel",
                "msp_local_ai_execute": "local_ai/execute",
            }
            if tname not in alias_map:
                return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": "UNKNOWN_TOOL"}}
            sub = self.handle_rpc({"jsonrpc": "2.0", "id": rpc_id, "method": alias_map[tname], "params": args})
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

        if method == "plan/verify":
            plan = params.get("query") if "query" in params else params.get("plan")
            return {"jsonrpc": "2.0", "id": rpc_id, "result": adapter.verify_plan(plan)}

        if method == "plan/execute_local":
            plan = params.get("query") if "query" in params else params.get("plan")
            title = str(params.get("title", "MSP Local Result"))[:120]
            # Check if consent elicitation is triggered (MRTR URL Mode)
            vr = adapter.verify_plan(plan)
            if not vr["valid"] and vr["errorCode"] == "CONSENT_REQUIRED" and params.get("elicitOnConsent", False):
                return {"jsonrpc": "2.0", "id": rpc_id, "result": self._make_elicitation("dpdp_pii_local_only")}

            if params.get("async", False):
                if not vr["valid"]:
                    return {"jsonrpc": "2.0", "id": rpc_id, "result": adapter.execute_local(plan, title=title)}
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
                    with self._tasks_lock:
                        if self._tasks[tid]["state"] == "cancelled":
                            return
                        self._tasks[tid]["state"] = "completed" if res.get("status") == "ok" else "failed"
                        self._tasks[tid]["progressBucket"] = "100%"
                        self._tasks[tid]["receipt"] = res if res.get("status") == "ok" else None

                threading.Thread(target=_worker, daemon=True).start()
                return {"jsonrpc": "2.0", "id": rpc_id, "result": validate_egress("tasks/status", init_state)}

            return {"jsonrpc": "2.0", "id": rpc_id, "result": adapter.execute_local(plan, title=title)}

        # Hybrid On-Prem Local AI Operator for unstructured PHI (requires out-of-band DPDP consent)
        if method == "local_ai/execute":
            consent_token = str(params.get("consentToken", ""))
            if not consent_token or self._approved_consents.get(consent_token) != "dpdp_phi_local_only":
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
            return {"jsonrpc": "2.0", "id": rpc_id, "result": receipt}

        return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": "METHOD_NOT_FOUND"}}


def start_http_server(router: MSPRouter, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            if self.path != "/msp":
                self.send_response(404)
                self.end_headers()
                return
            # Optional OAuth 2.1 + RFC 8707 Resource Indicator Bearer check
            if router.token_validator is not None:
                auth = self.headers.get("Authorization", "")
                token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
                if not token or not router.token_validator(token):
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
            resp = router.handle_rpc(req)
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
                run_id = self.path.split("/results/", 1)[1].removesuffix(".html")
                if not _RUN_RE.match(run_id):
                    self.send_response(400)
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
