"""MSP v0.2.1 Fail-Closed 0B Egress Gate.

Every outbound JSON-RPC response from an MSP server MUST pass through
`validate_egress(method, payload)`. If a single unexpected key, raw data row,
or non-allowlisted string appears, the gate fails closed and raises
EgressViolationError before any byte leaves the boundary.
"""

from __future__ import annotations

import re
from typing import Any, Dict

from jsonschema import Draft202012Validator, ValidationError

SAFE_IDENT_RE = r"^[a-z_][a-z0-9_]{0,63}$"
ENTITY_IDENT_RE = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"
UUID_RUN_RE = r"^run_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

ROW_BUCKETS = ["0", "<20", "1-10", "10-100", "100-1k", "1k-10k", "10k+"]
EXEC_BUCKETS = ["<100ms", "100ms-1s", "1s+"]

STRUCTURAL_ERROR_CODES = {
    "SYNTAX_ERROR": -32020,
    "UNKNOWN_ENTITY": -32021,
    "UNKNOWN_FIELD": -32022,
    "TYPE_MISMATCH": -32023,
    "POLICY_DENIED": -32024,
    "CONSENT_REQUIRED": -32025,
    "RATE_LIMITED": -32026,
    "TIMEOUT": -32027,
    "RUNTIME_ERROR": -32028,
    "EGRESS_BLOCKED": -32099,
}

RECEIPT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "status",
        "runId",
        "resultHandle",
        "renderedTo",
        "rowCountBucket",
        "executionBucket",
        "outputSchema",
        "dataEgressBytes",
    ],
    "properties": {
        "status": {"type": "string", "enum": ["ok"]},
        "runId": {"type": "string", "pattern": UUID_RUN_RE},
        "resultHandle": {"type": "string", "pattern": r"^local://results/" + UUID_RUN_RE[1:]},
        "renderedTo": {"type": "string", "enum": ["human_ui", "local_terminal", "local_html"]},
        "rowCountBucket": {"type": "string", "enum": ROW_BUCKETS},
        "executionBucket": {"type": "string", "enum": EXEC_BUCKETS},
        "outputSchema": {
            "type": "array",
            "maxItems": 64,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "type"],
                "properties": {
                    "name": {"type": "string", "pattern": SAFE_IDENT_RE},
                    "type": {"type": "string", "maxLength": 32},
                },
            },
        },
        "dataEgressBytes": {"type": "integer", "const": 0},
    },
}

POLICY_REASONS = [
    "DISALLOWED_FUNCTION",
    "MISSING_LIMIT",
    "LIMIT_OUT_OF_BOUNDS",
    "SELECT_STAR",
    "SYSTEM_CATALOG",
    "RESTRICTED_FIELD",
    "MULTI_STATEMENT",
    "RECURSIVE_CTE",
    "UNSAFE_ALIAS",
    "NON_SELECT",
    "INVALID_AST",
]

VERIFY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["valid", "errorCode", "policyReason", "checkedEntities", "outputSchema", "dataEgressBytes"],
    "properties": {
        "valid": {"type": "boolean"},
        "errorCode": {"type": ["string", "null"], "enum": list(STRUCTURAL_ERROR_CODES.keys()) + [None]},
        "policyReason": {"type": ["string", "null"], "enum": POLICY_REASONS + [None]},
        "checkedEntities": {
            "type": "array",
            "maxItems": 32,
            "items": {"type": "string", "pattern": ENTITY_IDENT_RE},
        },
        "outputSchema": RECEIPT_SCHEMA["properties"]["outputSchema"],
        "dataEgressBytes": {"type": "integer", "const": 0},
    },
}

ERROR_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["status", "code", "errorCode", "policyReason", "dataEgressBytes"],
    "properties": {
        "status": {"type": "string", "enum": ["error"]},
        "code": {"type": "integer", "minimum": -32099, "maximum": -32020},
        "errorCode": {"type": "string", "enum": list(STRUCTURAL_ERROR_CODES.keys())},
        "policyReason": {"type": ["string", "null"], "enum": POLICY_REASONS + [None]},
        "dataEgressBytes": {"type": "integer", "const": 0},
    },
}

TASK_STATUS_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["taskId", "state", "progressBucket", "receipt", "dataEgressBytes"],
    "properties": {
        "taskId": {"type": "string", "pattern": r"^task_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},
        "state": {"type": "string", "enum": ["queued", "running", "completed", "cancelled", "failed"]},
        "progressBucket": {"type": "string", "enum": ["0%", "25%", "50%", "75%", "100%"]},
        "receipt": {"type": ["object", "null"]},
        "dataEgressBytes": {"type": "integer", "const": 0},
    },
}

ELICITATION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["status", "elicitationMode", "consentUrl", "consentScope", "errorCode", "dataEgressBytes"],
    "properties": {
        "status": {"type": "string", "enum": ["input_required"]},
        "elicitationMode": {"type": "string", "enum": ["url"]},
        "consentUrl": {"type": "string", "pattern": r"^local://consent/dpdp/[0-9a-f-]+$"},
        "consentScope": {"type": "string", "enum": ["dpdp_phi_local_only", "dpdp_pii_local_only"]},
        "errorCode": {"type": "string", "const": "CONSENT_REQUIRED"},
        "dataEgressBytes": {"type": "integer", "const": 0},
    },
}

_VALIDATORS = {
    "plan/execute_local": Draft202012Validator(RECEIPT_SCHEMA),
    "plan/verify": Draft202012Validator(VERIFY_SCHEMA),
    "error": Draft202012Validator(ERROR_SCHEMA),
    "tasks/status": Draft202012Validator(TASK_STATUS_SCHEMA),
    "elicitation": Draft202012Validator(ELICITATION_SCHEMA),
}


class EgressViolationError(RuntimeError):
    """Raised when an outbound MSP payload violates Zero-Data Egress invariants."""


def bucket_row_count(n: int, touches_sensitive: bool = False, k: int = 20) -> str:
    if touches_sensitive and n < k:
        return "<20"
    if n == 0:
        return "0"
    if n <= 10:
        return "1-10"
    if n <= 100:
        return "10-100"
    if n <= 1000:
        return "100-1k"
    if n <= 10000:
        return "1k-10k"
    return "10k+"


def bucket_exec_ms(ms: float) -> str:
    if ms < 100:
        return "<100ms"
    if ms < 1000:
        return "100ms-1s"
    return "1s+"


def validate_safe_profile_values(values: list[str], max_len: int = 64, max_items: int = 50) -> list[str]:
    """Ensure k-anonymous enum values contain no free-text/PII-like payloads."""
    if len(values) > max_items:
        raise EgressViolationError(f"safeProfile exceeds max_items={max_items}")
    cleaned = []
    for v in values:
        if not isinstance(v, str) or len(v) > max_len:
            raise EgressViolationError("safeProfile value exceeds length or type bound")
        if re.search(r"[\r\n\t]", v) or re.search(r"\b\d{10,16}\b", v) or "@" in v:
            raise EgressViolationError("safeProfile value triggered PII/control-char guard")
        cleaned.append(v)
    return cleaned


def validate_egress(kind: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Fail-closed validation of outbound MSP payloads."""
    validator = _VALIDATORS.get(kind)
    if validator is None:
        raise EgressViolationError(f"Unknown egress schema kind: {kind}")
    try:
        validator.validate(payload)
    except ValidationError as exc:
        raise EgressViolationError(f"0B Egress Gate blocked payload ({kind}): {exc.message}") from exc
    return payload
