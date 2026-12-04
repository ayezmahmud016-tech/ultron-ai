"""Owner-scoped short-lived TURN credentials for WebRTC clients."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from urllib.parse import urlsplit


DEFAULT_STUN_URLS = ("stun:stun.l.google.com:19302",)


def build_ice_server_config(owner_id: str, *, environ=None, now: int | None = None) -> dict:
    """Return public STUN config plus ephemeral coturn REST credentials if configured."""
    if not isinstance(owner_id, str) or not owner_id.strip() or len(owner_id) > 256:
        raise ValueError("A valid owner identity is required")
    env = os.environ if environ is None else environ
    servers = [{"urls": list(DEFAULT_STUN_URLS)}]
    urls_raw = env.get("ULTRON_TURN_URLS", "").strip()
    shared_secret = env.get("ULTRON_TURN_SHARED_SECRET", "")
    if not urls_raw and not shared_secret:
        return {"ice_servers": servers, "turn_configured": False}
    if not urls_raw or not shared_secret or len(shared_secret) < 32:
        raise ValueError("TURN server configuration is incomplete")
    urls = [item.strip() for item in urls_raw.split(",") if item.strip()]
    if not urls or len(urls) > 8:
        raise ValueError("TURN URL configuration is invalid")
    for url in urls:
        scheme, separator, remainder = url.partition(":")
        authority = remainder.lstrip("/").split("?", 1)[0] if separator else ""
        parsed = urlsplit("https://" + authority)
        if scheme not in {"turn", "turns"} or not parsed.hostname:
            raise ValueError("TURN URLs must use turn: or turns:")
    ttl = int(env.get("ULTRON_TURN_CREDENTIAL_TTL_SECONDS", "600"))
    if not 60 <= ttl <= 3600:
        raise ValueError("TURN credential TTL must be between 60 and 3600 seconds")
    expiry = (int(time.time()) if now is None else int(now)) + ttl
    owner_tag = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:24]
    username = f"{expiry}:{owner_tag}"
    digest = hmac.new(shared_secret.encode("utf-8"), username.encode("utf-8"), hashlib.sha1).digest()
    credential = base64.b64encode(digest).decode("ascii")
    servers.append({"urls": urls, "username": username, "credential": credential})
    return {"ice_servers": servers, "turn_configured": True, "expires_at": expiry}
