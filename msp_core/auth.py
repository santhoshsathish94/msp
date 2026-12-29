"""MSP v0.2.1 OAuth 2.1 + RFC 8707 Resource Indicators + RFC 9728 Metadata.

Supports:
- Pure-stdlib HS256 JWT verification (zero external crypto dependencies)
- Optional RS256 / JWKS asymmetric verification (for Keycloak / Entra / Okta)
  when `cryptography` is installed and `jwks_keys` (dict of kid -> PEM/public key)
  is provided.
- Returns full verified claims (including `sub` actor identity for DPDP audit
  logging and session-bound `/results/<run_id>` authorization!).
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


def sign_result_url(run_id: str, actor: str, signing_secret: str) -> str:
    """Produce a session-bound HMAC signature tying `run_id` strictly to `actor`."""
    msg = f"{run_id}:{actor}".encode("utf-8")
    return hmac.new(signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:32]


class OAuth21Verifier:
    """Validates OAuth 2.1 Bearer JWTs (HS256 or RS256/JWKS) with RFC 8707 `aud` & RFC 9207 `iss`."""

    def __init__(
        self,
        secret: Optional[str] = None,
        expected_issuer: str = "https://auth.hospital.internal",
        resource_indicator: str = "https://msp.hospital.internal",
        required_scope: str = "msp:zero_data",
        rs256_public_keys: Optional[Dict[str, bytes]] = None,
    ) -> None:
        self.secret = secret
        self.expected_issuer = expected_issuer
        self.resource_indicator = resource_indicator
        self.required_scope = required_scope
        self.rs256_public_keys = rs256_public_keys or {}

    def protected_resource_metadata(self) -> Dict[str, Any]:
        """RFC 9728 OAuth 2.0 Protected Resource Metadata document."""
        return {
            "resource": self.resource_indicator,
            "authorization_servers": [self.expected_issuer],
            "scopes_supported": [self.required_scope, "msp:structure:read", "msp:plan:execute_local"],
            "bearer_methods_supported": ["header"],
            "signing_algs_supported": ["RS256", "HS256"],
            "msp_egress_policy": "ZERO_DATA",
        }

    def verify_claims(self, token: str) -> Optional[Dict[str, Any]]:
        """Verify JWT signature & claims; return claims dict (with `sub`) or None."""
        try:
            parts = token.split(".")
            if len(parts) != 3:
                return None
            h_b64, p_b64, s_b64 = parts
            header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
            alg = header.get("alg")
            signing_input = f"{h_b64}.{p_b64}".encode("ascii")
            actual_sig = _b64url_decode(s_b64)

            if alg == "HS256":
                if not self.secret:
                    return None
                expected_sig = hmac.new(self.secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
                if not hmac.compare_digest(expected_sig, actual_sig):
                    return None
            elif alg == "RS256":
                kid = header.get("kid", "default")
                pem = self.rs256_public_keys.get(kid)
                if not pem:
                    return None
                from cryptography.hazmat.primitives import hashes, serialization
                from cryptography.hazmat.primitives.asymmetric import padding

                pub = serialization.load_pem_public_key(pem)
                pub.verify(actual_sig, signing_input, padding.PKCS1v15(), hashes.SHA256())
            else:
                return None

            claims: Dict[str, Any] = json.loads(_b64url_decode(p_b64).decode("utf-8"))
            now = int(time.time())
            if int(claims.get("exp", 0)) <= now:
                return None
            if claims.get("iss") != self.expected_issuer:
                return None
            aud = claims.get("aud")
            aud_ok = (aud == self.resource_indicator) or (isinstance(aud, list) and self.resource_indicator in aud)
            if not aud_ok:
                return None
            scopes = str(claims.get("scope", "")).split()
            if self.required_scope and self.required_scope not in scopes:
                return None
            return claims
        except Exception:
            return None

    def verify_token(self, token: str) -> bool:
        return self.verify_claims(token) is not None
