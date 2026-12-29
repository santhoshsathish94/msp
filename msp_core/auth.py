"""MSP v0.2.1 OAuth 2.1 + RFC 8707 Resource Indicators + RFC 9728 Metadata.

Pure-stdlib HS256 JWT validator (zero external crypto dependencies) verifying:
- Signature (constant-time HMAC-SHA256)
- `exp` expiration check
- `iss` issuer match (RFC 9207)
- `aud` Resource Indicator match (RFC 8707 — prevents token passthrough!)
- Required `scope` check
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


def issue_hs256_jwt(payload: Dict[str, Any], secret: str) -> str:
    """Helper for local testing & dev token issuance (HS256)."""
    header = {"alg": "HS256", "typ": "JWT"}
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), f"{h_b64}.{p_b64}".encode("ascii"), hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


class OAuth21Verifier:
    """Validates OAuth 2.1 Bearer JWTs with RFC 8707 `aud` & RFC 9207 `iss` checks."""

    def __init__(
        self,
        secret: str,
        expected_issuer: str,
        resource_indicator: str,
        required_scope: str = "msp:zero_data",
    ) -> None:
        self.secret = secret
        self.expected_issuer = expected_issuer
        self.resource_indicator = resource_indicator
        self.required_scope = required_scope

    def protected_resource_metadata(self) -> Dict[str, Any]:
        """RFC 9728 OAuth 2.0 Protected Resource Metadata document."""
        return {
            "resource": self.resource_indicator,
            "authorization_servers": [self.expected_issuer],
            "scopes_supported": [self.required_scope, "msp:structure:read", "msp:plan:execute_local"],
            "bearer_methods_supported": ["header"],
            "msp_egress_policy": "ZERO_DATA",
        }

    def verify_token(self, token: str) -> bool:
        try:
            parts = token.split(".")
            if len(parts) != 3:
                return False
            h_b64, p_b64, s_b64 = parts
            header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
            if header.get("alg") != "HS256":
                return False
            expected_sig = hmac.new(
                self.secret.encode("utf-8"),
                f"{h_b64}.{p_b64}".encode("ascii"),
                hashlib.sha256,
            ).digest()
            actual_sig = _b64url_decode(s_b64)
            if not hmac.compare_digest(expected_sig, actual_sig):
                return False
            claims: Dict[str, Any] = json.loads(_b64url_decode(p_b64).decode("utf-8"))
            now = int(time.time())
            if int(claims.get("exp", 0)) <= now:
                return False
            if claims.get("iss") != self.expected_issuer:
                return False
            aud = claims.get("aud")
            aud_ok = (aud == self.resource_indicator) or (isinstance(aud, list) and self.resource_indicator in aud)
            if not aud_ok:
                return False
            scopes = str(claims.get("scope", "")).split()
            if self.required_scope and self.required_scope not in scopes:
                return False
            return True
        except Exception:
            return False
