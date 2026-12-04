"""Supabase Auth bearer-token verification for ULTRON's single-owner deployment.

Tokens are validated by the Supabase Auth user endpoint. This also supports legacy
HS256 projects without handling or storing the project's JWT signing secret.
"""
from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx


class SupabaseAuthenticationError(ValueError):
    """Raised when a Supabase access token is invalid or not the configured owner."""


class SupabaseAuthVerifier:
    def __init__(
        self,
        project_url: str,
        publishable_key: str,
        owner_subject: str,
        owner_id: str,
        *,
        timeout_seconds: float = 5.0,
        client: Any | None = None,
    ) -> None:
        parsed = urlparse(project_url.rstrip("/"))
        if parsed.scheme != "https" or not parsed.netloc or parsed.path:
            raise ValueError("Supabase project URL must be an HTTPS origin")
        if not publishable_key or len(publishable_key) < 12:
            raise ValueError("Supabase publishable key is missing or invalid")
        try:
            self.owner_subject = str(UUID(owner_subject))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Configured Supabase owner subject must be a UUID") from exc
        if not owner_id or len(owner_id) > 128:
            raise ValueError("Configured ULTRON owner ID is invalid")
        if not 1 <= timeout_seconds <= 15:
            raise ValueError("Supabase Auth timeout must be between 1 and 15 seconds")
        self.user_url = parsed.geturl().rstrip("/") + "/auth/v1/user"
        self.publishable_key = publishable_key
        self.owner_id = owner_id
        self.timeout_seconds = timeout_seconds
        self._client = client

    @classmethod
    def from_environment(cls) -> "SupabaseAuthVerifier":
        required = {
            "SUPABASE_URL": os.environ.get("SUPABASE_URL"),
            "SUPABASE_PUBLISHABLE_KEY": os.environ.get("SUPABASE_PUBLISHABLE_KEY"),
            "ULTRON_SUPABASE_OWNER_SUBJECT": os.environ.get("ULTRON_SUPABASE_OWNER_SUBJECT"),
            "ULTRON_OWNER_ID": os.environ.get("ULTRON_OWNER_ID"),
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError("Missing Supabase Auth configuration: " + ", ".join(missing))
        return cls(**{
            "project_url": required["SUPABASE_URL"],
            "publishable_key": required["SUPABASE_PUBLISHABLE_KEY"],
            "owner_subject": required["ULTRON_SUPABASE_OWNER_SUBJECT"],
            "owner_id": required["ULTRON_OWNER_ID"],
        })

    def verify_access(self, token: str) -> dict[str, str]:
        if not isinstance(token, str) or not 20 <= len(token) <= 16384:
            raise SupabaseAuthenticationError("Invalid access token")
        headers = {
            "apikey": self.publishable_key,
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
        }
        try:
            if self._client is not None:
                response = self._client.get(self.user_url, headers=headers, timeout=self.timeout_seconds)
            else:
                with httpx.Client(timeout=self.timeout_seconds, follow_redirects=False) as client:
                    response = client.get(self.user_url, headers=headers)
        except httpx.HTTPError as exc:
            raise SupabaseAuthenticationError("Supabase Auth could not validate the session") from exc
        if response.status_code != 200:
            raise SupabaseAuthenticationError("Invalid or expired Supabase session")
        try:
            user = response.json()
            subject = str(UUID(user["id"]))
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise SupabaseAuthenticationError("Supabase Auth returned an invalid user") from exc
        if subject != self.owner_subject:
            raise SupabaseAuthenticationError("This Supabase account is not the configured ULTRON owner")
        email = user.get("email")
        return {"owner_id": self.owner_id, "username": email if isinstance(email, str) else "owner"}
