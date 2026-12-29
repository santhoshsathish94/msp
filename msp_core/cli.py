"""MSP v0.2.1 CLI Entrypoint (`stdio` MCP 2.0 server & Streamable HTTP server).

Usage:
  python -m msp_core.cli stdio
  python -m msp_core.cli serve --host 127.0.0.1 --port 8765
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .adapters.fhir_hospital import FHIRHospitalAdapter
from .http_server import MSPRouter, start_http_server


def build_default_router(results_dir: Path) -> MSPRouter:
    return MSPRouter(
        adapters={"hospital_fhir_r4": FHIRHospitalAdapter(results_dir=results_dir)},
        results_dir=results_dir,
    )


def run_stdio(router: MSPRouter) -> int:
    """Stateless JSON-RPC 2.0 over stdio (compatible with MCP 2.0 desktop/IDE clients)."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            resp = router.handle_rpc(req)
        except Exception:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "PARSE_ERROR"}}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="msp-cli", description="MSP v0.2.1 Zero-Data Egress Server")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stdio", help="Run stateless JSON-RPC 2.0 over stdio (MCP 2.0 compatible)")
    p_serve = sub.add_parser("serve", help="Run stateless Streamable HTTP server + local Human-UI sink")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    parser.add_argument("--results-dir", default="local_results")

    args = parser.parse_args(argv)
    router = build_default_router(Path(args.results_dir))

    if args.cmd == "stdio":
        return run_stdio(router)

    httpd = start_http_server(router, host=args.host, port=args.port)
    print(f"MSP v0.2.1 HTTP server listening on http://{args.host}:{args.port}/msp (0 B data egress)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
