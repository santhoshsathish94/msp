"""MSP v0.2.1 Stateless Streamable HTTP Server (MCP 2.0 `2026-07-28` Aligned).

Endpoints:
- POST /msp            : Stateless JSON-RPC 2.0 (canonical MSP + dual-bound MCP 2.0 tools/list & tools/call)
- GET  /results/<run>  : Local-only Human-UI HTML sink (real results rendered directly to the human)
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

from .egress_gate import UUID_RUN_RE

_RUN_RE = re.compile(UUID_RUN_RE)


class MSPRouter:
    """Stateless multi-adapter MSP & MCP 2.0 JSON-RPC 2.0 dispatcher."""

    def __init__(self, adapters: Dict[str, Any], results_dir: Path) -> None:
        self.adapters = adapters
        self.results_dir = results_dir

    def _mcp_tools_list(self) -> Dict[str, Any]:
        return {
            "tools": [
                {"name": "msp_server_discover", "description": "Stateless MSP capability manifest (0 B data egress)"},
                {"name": "msp_structure_list", "description": "List allowlisted data sources across SQL, FHIR, and CSV"},
                {"name": "msp_structure_describe", "description": "Export Universal Structure IR (zero rows, default-deny sensitivity)"},
                {"name": "msp_plan_verify", "description": "Static AST + policy verification (zero execution)"},
                {"name": "msp_plan_execute_local", "description": "Execute locally -> Human-UI sink -> return Zero-Data Receipt"},
            ]
        }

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
            return {"jsonrpc": "2.0", "id": rpc_id, "result": adapter.execute_local(plan, title=title)}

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
