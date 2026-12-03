"""Short-lived HMAC approval tokens.

Token issuance must happen only after the application authenticates the owner.
The HMAC secret belongs in a deployment secret manager/environment variable and
must never be committed, logged, or exposed to a client.
"""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4


class ApprovalTokenError(ValueError):
    """Invalid, expired, mis-scoped, or replayed approval token."""


@dataclass(frozen=True)
class ApprovalClaims:
    task_id: str
    approval_id: str
    approved: bool
    subject: str
    nonce: str
    issued_at: int
    expires_at: int


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class ApprovalTokenSigner:
    def __init__(self, secret: bytes | str, *, issuer: str = "ultron",
                 audience: str = "ultron-core", max_ttl_seconds: int = 300) -> None:
        self._secret = secret.encode("utf-8") if isinstance(secret, str) else secret
        if len(self._secret) < 32:
            raise ValueError("Approval HMAC secret must contain at least 32 bytes")
        if not 1 <= max_ttl_seconds <= 900:
            raise ValueError("max_ttl_seconds must be between 1 and 900")
        self.issuer = issuer
        self.audience = audience
        self.max_ttl_seconds = max_ttl_seconds

    @classmethod
    def from_environment(cls) -> "ApprovalTokenSigner":
        secret = os.environ.get("ULTRON_APPROVAL_HMAC_SECRET")
        if not secret:
            raise RuntimeError("ULTRON_APPROVAL_HMAC_SECRET is not configured")
        return cls(secret)

    def issue(self, *, task_id: str, approval_id: str, approved: bool,
              subject: str, ttl_seconds: int = 120,
              now_epoch: int | None = None) -> str:
        """Issue only after an upstream owner-authentication check succeeds."""
        if not task_id or not approval_id or not subject:
            raise ValueError("task_id, approval_id, and authenticated subject are required")
        if type(approved) is not bool:
            raise ValueError("approved must be a boolean")
        if not 1 <= ttl_seconds <= self.max_ttl_seconds:
            raise ValueError("Requested token lifetime exceeds policy")
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        payload = {
            "iss": self.issuer, "aud": self.audience,
            "task_id": task_id, "approval_id": approval_id,
            "approved": approved, "sub": subject,
            "iat": now, "exp": now + ttl_seconds, "nonce": str(uuid4()),
        }
        encoded = _b64encode(json.dumps(payload, separators=(",", ":"),
                                         sort_keys=True).encode("utf-8"))
        signature = hmac.new(self._secret, encoded.encode("ascii"), hashlib.sha256).digest()
        return encoded + "." + _b64encode(signature)

    def verify(self, token: str, *, now_epoch: int | None = None) -> ApprovalClaims:
        if not isinstance(token, str) or len(token) > 4096 or token.count(".") != 1:
            raise ApprovalTokenError("Malformed approval token")
        encoded, supplied_signature = token.split(".", 1)
        try:
            expected = hmac.new(self._secret, encoded.encode("ascii"), hashlib.sha256).digest()
            actual = _b64decode(supplied_signature)
            if not hmac.compare_digest(expected, actual):
                raise ApprovalTokenError("Invalid approval token signature")
            payload: dict[str, Any] = json.loads(_b64decode(encoded))
        except ApprovalTokenError:
            raise
        except Exception as exc:
            raise ApprovalTokenError("Malformed approval token") from exc

        now = int(time.time()) if now_epoch is None else int(now_epoch)
        required = {"iss", "aud", "task_id", "approval_id", "approved",
                    "sub", "iat", "exp", "nonce"}
        if set(payload) != required:
            raise ApprovalTokenError("Approval token claims are incomplete or unexpected")
        if payload["iss"] != self.issuer or payload["aud"] != self.audience:
            raise ApprovalTokenError("Approval token has the wrong issuer or audience")
        if type(payload["approved"]) is not bool:
            raise ApprovalTokenError("Approval decision must be boolean")
        if not all(isinstance(payload[k], str) and payload[k]
                   for k in ("task_id", "approval_id", "sub", "nonce")):
            raise ApprovalTokenError("Approval token identity claims are invalid")
        if type(payload["iat"]) is not int or type(payload["exp"]) is not int:
            raise ApprovalTokenError("Approval token timestamps are invalid")
        lifetime = payload["exp"] - payload["iat"]
        if lifetime < 1 or lifetime > self.max_ttl_seconds:
            raise ApprovalTokenError("Approval token lifetime is invalid")
        if payload["iat"] > now + 30 or payload["exp"] <= now:
            raise ApprovalTokenError("Approval token is expired or not yet valid")
        return ApprovalClaims(
            task_id=payload["task_id"], approval_id=payload["approval_id"],
            approved=payload["approved"], subject=payload["sub"],
            nonce=payload["nonce"], issued_at=payload["iat"],
            expires_at=payload["exp"],
        )
