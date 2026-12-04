"""Linux Unix-domain-socket broker for PID-bound, one-use agent credentials.

The broker runs in the trusted parent. It never exposes a network listener. A ticket
is bound to one child PID, agent, credential, purpose and short expiry. Linux
SO_PEERCRED verifies the connecting process identity. Use a distinct OS/container
identity as well: same-UID processes may still inspect one another on permissive hosts.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import stat
import threading
import time
from pathlib import Path
from typing import Any


class CredentialBrokerError(RuntimeError):
    """A credential request failed without disclosing secret material."""


class UnixCredentialBroker:
    def __init__(self, vault: Any, socket_path: str, signing_key: bytes,
                 *, ticket_ttl_seconds: int = 30) -> None:
        if not hasattr(socket, "SO_PEERCRED"):
            raise RuntimeError("Credential broker requires Linux SO_PEERCRED support")
        if len(signing_key) < 32:
            raise ValueError("Broker signing key must contain at least 32 bytes")
        if not 1 <= ticket_ttl_seconds <= 120:
            raise ValueError("ticket_ttl_seconds must be between 1 and 120")
        self._vault = vault
        self._path = Path(socket_path)
        self._key = bytes(signing_key)
        self._ttl = ticket_ttl_seconds
        self._lock = threading.Lock()
        self._issued: dict[str, dict[str, Any]] = {}
        self._consumed: set[str] = set()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._server: socket.socket | None = None

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("Credential broker is already started")
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self._path.parent, 0o700)
        if self._path.exists():
            raise RuntimeError("Broker socket path already exists")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self._path))
        os.chmod(self._path, stat.S_IRUSR | stat.S_IWUSR)
        server.listen(16)
        server.settimeout(0.2)
        self._server = server
        self._thread = threading.Thread(target=self._serve, name="ultron-credential-broker", daemon=True)
        self._thread.start()

    def issue_ticket(self, *, pid: int, agent_id: str, credential_id: str,
                     purpose: str) -> str:
        if type(pid) is not int or pid <= 1:
            raise ValueError("A valid child PID is required")
        if not agent_id or not credential_id or not purpose:
            raise ValueError("Agent, credential and purpose are required")
        now = int(time.time())
        nonce = secrets.token_urlsafe(24)
        claims = {"pid": pid, "agent_id": agent_id, "credential_id": credential_id,
                  "purpose": purpose, "iat": now, "exp": now + self._ttl, "nonce": nonce}
        raw = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode()
        sig = hmac.new(self._key, raw, hashlib.sha256).hexdigest()
        with self._lock:
            self._issued[nonce] = claims
        return secrets.token_urlsafe(8) + "." + raw.hex() + "." + sig

    def _verify_ticket(self, ticket: str, peer_pid: int) -> dict[str, Any]:
        try:
            _prefix, raw_hex, supplied_sig = ticket.split(".", 2)
            raw = bytes.fromhex(raw_hex)
            claims = json.loads(raw)
            expected = hmac.new(self._key, raw, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, supplied_sig):
                raise ValueError
            nonce = claims["nonce"]
            with self._lock:
                registered = self._issued.get(nonce)
                if nonce in self._consumed or registered != claims:
                    raise ValueError
                if claims["pid"] != peer_pid or claims["exp"] <= int(time.time()):
                    raise ValueError
                self._consumed.add(nonce)
                self._issued.pop(nonce, None)
            return claims
        except Exception as exc:
            raise CredentialBrokerError("Credential request denied") from exc

    def _handle(self, conn: socket.socket) -> None:
        try:
            peer_pid, _uid, _gid = __import__("struct").unpack(
                "3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            conn.settimeout(2.0)
            chunks = bytearray()
            while len(chunks) <= 8192:
                part = conn.recv(8193 - len(chunks))
                if not part:
                    break
                chunks.extend(part)
                if b"\n" in chunks:
                    break
            if len(chunks) > 8192 or b"\n" not in chunks:
                raise CredentialBrokerError("Credential request denied")
            request = json.loads(bytes(chunks).split(b"\n", 1)[0])
            claims = self._verify_ticket(request["ticket"], peer_pid)
            secret = self._vault.resolve_for_agent(
                claims["credential_id"], claims["agent_id"], claims["purpose"])
            response = {"ok": True, "secret": secret}
        except Exception:
            # Deliberately generic: never return exception text or secret-bearing context.
            response = {"ok": False, "error": "credential_request_denied"}
        try:
            conn.sendall(json.dumps(response, separators=(",", ":")).encode() + b"\n")
        except OSError:
            pass

    def _serve(self) -> None:
        assert self._server is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                self._handle(conn)

    @staticmethod
    def request(socket_path: str, ticket: str, *, timeout: float = 3.0) -> str:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(timeout)
            client.connect(socket_path)
            client.sendall(json.dumps({"ticket": ticket}, separators=(",", ":")).encode() + b"\n")
            data = bytearray()
            while len(data) <= 65536:
                part = client.recv(65537 - len(data))
                if not part:
                    break
                data.extend(part)
                if b"\n" in data:
                    break
            response = json.loads(bytes(data).split(b"\n", 1)[0])
            if response.get("ok") is not True or not isinstance(response.get("secret"), str):
                raise CredentialBrokerError("Credential request denied")
            return response["secret"]
        except CredentialBrokerError:
            raise
        except Exception as exc:
            raise CredentialBrokerError("Credential broker unavailable") from exc
        finally:
            client.close()

    def close(self) -> None:
        self._stop.set()
        if self._server is not None:
            self._server.close()
        if self._thread is not None:
            self._thread.join(timeout=2)
        try:
            self._path.unlink(missing_ok=True)
        except OSError:
            pass

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_exc):
        self.close()
