"""MSP v0.2.1 Append-Only Hash-Chained Audit Log (DPDP Act / HIPAA Ready).

Records every structural verification, local execution, consent elicitation,
and policy block in a tamper-evident SHA-256 hash chain (JSONL).
NEVER logs raw data rows, PII, or PHI — only actor `sub`, timestamp, sourceId,
method, outcome/errorCode, runId, and `dataEgressBytes: 0`.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional


class AuditLogger:
    """Thread-safe, append-only SHA-256 hash-chained JSONL audit ledger."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._prev_hash = self._load_last_hash()

    def _load_last_hash(self) -> str:
        if not self.log_path.exists():
            return "GENESIS"
        last = "GENESIS"
        with self.log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        last = json.loads(line).get("entryHash", last)
                    except Exception:
                        pass
        return last

    def record(
        self,
        actor: str,
        method: str,
        source_id: Optional[str],
        outcome: str,
        run_id: Optional[str] = None,
        error_code: Optional[str] = None,
        policy_reason: Optional[str] = None,
        data_egress_bytes: int = 0,
    ) -> Dict[str, Any]:
        with self._lock:
            entry: Dict[str, Any] = {
                "ts": int(time.time()),
                "actor": actor,
                "method": method,
                "sourceId": source_id,
                "outcome": outcome,
                "runId": run_id,
                "errorCode": error_code,
                "policyReason": policy_reason,
                "dataEgressBytes": data_egress_bytes,
                "prevHash": self._prev_hash,
            }
            canonical = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode("utf-8")
            entry_hash = hashlib.sha256(canonical).hexdigest()
            entry["entryHash"] = entry_hash
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, separators=(",", ":")) + "\n")
            self._prev_hash = entry_hash
            return entry

    @staticmethod
    def verify_chain(log_path: Path) -> bool:
        """Deterministically verify that no line in the audit log was altered or deleted."""
        if not log_path.exists():
            return True
        expected_prev = "GENESIS"
        with log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                actual_hash = obj.pop("entryHash", None)
                if obj.get("prevHash") != expected_prev:
                    return False
                canonical = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
                if hashlib.sha256(canonical).hexdigest() != actual_hash:
                    return False
                expected_prev = actual_hash
        return True
