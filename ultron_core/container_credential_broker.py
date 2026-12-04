"""Per-execution Linux Unix-socket credential bridge for Docker agents."""
from __future__ import annotations
import json
import os
import re
import select
import socket
import stat
import struct
import threading
from pathlib import Path
from typing import Any, Callable
from .container_credential_gate import ContainerCredentialGate

_CONTAINER_ID = re.compile(r"^[0-9a-f]{64}$")
SOCKET_IN_CONTAINER = "/tmp/ultron-credentials.sock"


def _pidfd_alive(pidfd: int) -> bool:
    """Return false once the exact process referenced by pidfd has exited."""
    poller = select.poll()
    poller.register(pidfd, select.POLLIN | select.POLLHUP | select.POLLERR)
    return not bool(poller.poll(0))


class ContainerCredentialBrokerError(RuntimeError):
    """A credential request failed without exposing secret material."""


def linux_cgroup_peer_verifier(proc_root: str | Path = "/proc") -> Callable[[int, str], bool]:
    """Verify a host PID's exact Docker ID in its cgroup path; unsupported layouts deny."""
    root = Path(proc_root)
    def verify(peer_pid: int, container_id: str) -> bool:
        if type(peer_pid) is not int or peer_pid <= 1 or not _CONTAINER_ID.fullmatch(container_id):
            return False
        try:
            lines = (root / str(peer_pid) / "cgroup").read_text(encoding="ascii").splitlines()
        except (OSError, UnicodeError):
            return False
        for line in lines:
            parts = line.split(":", 2)
            if len(parts) != 3:
                continue
            for component in parts[2].split("/"):
                if component.startswith("docker-") and component.endswith(".scope"):
                    component = component[7:-6]
                if component == container_id:
                    return True
        return False
    return verify


class ContainerUnixCredentialBroker:
    """Short-lived socket mounted into one container and bound to one agent identity."""
    def __init__(self, vault: Any, socket_path: str | Path, *, agent_id: str,
                 container_id_provider: Callable[[], str | None],
                 peer_belongs_to_container: Callable[[int, str], bool] | None = None,
                 expected_uid: int = 65532, expected_gid: int = 65532) -> None:
        if not agent_id or not callable(container_id_provider):
            raise ValueError("Fixed agent and container identity provider are required")
        if not callable(getattr(vault, "resolve_for_agent", None)):
            raise TypeError("A compatible credential vault is required")
        if type(expected_uid) is not int or expected_uid < 0 or type(expected_gid) is not int or expected_gid < 0:
            raise ValueError("Expected UID/GID must be non-negative integers")
        self._vault = vault
        self._path = Path(socket_path)
        self._agent_id = agent_id
        self._container_id_provider = container_id_provider
        self._membership = peer_belongs_to_container or linux_cgroup_peer_verifier()
        self._uid = expected_uid
        self._gid = expected_gid
        self._server = None
        self._thread = None
        self._stop = threading.Event()

    def start(self) -> None:
        if not hasattr(socket, "SO_PEERCRED") or not hasattr(os, "pidfd_open"):
            raise RuntimeError("Linux SO_PEERCRED and pidfd_open support are required")
        if self._thread is not None:
            raise RuntimeError("Broker already started")
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self._path.parent, 0o700)
        if self._path.exists():
            raise RuntimeError("Socket path already exists")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self._path))
        # The private parent and one-container mount constrain access; container UID 65532 connects.
        os.chmod(self._path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP |
                 stat.S_IWGRP | stat.S_IROTH | stat.S_IWOTH)
        server.listen(8)
        server.settimeout(0.2)
        self._server = server
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _handle(self, conn: socket.socket) -> None:
        try:
            pid, uid, gid = struct.unpack("3i", conn.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
            # pidfd pins the process identity and prevents PID-reuse confusion.
            pidfd = os.pidfd_open(pid, 0)
            try:
                if not _pidfd_alive(pidfd):
                    raise ValueError
                conn.settimeout(2.0)
                data = bytearray()
                while len(data) <= 4096:
                    chunk = conn.recv(4097 - len(data))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if b"\n" in data:
                        break
                if len(data) > 4096 or b"\n" not in data:
                    raise ValueError
                request = json.loads(bytes(data).split(b"\n", 1)[0])
                credential_id, purpose = request.get("credential_id"), request.get("purpose")
                if not isinstance(credential_id, str) or not credential_id or not isinstance(purpose, str) or not purpose:
                    raise ValueError
                container_id = self._container_id_provider()
                if not isinstance(container_id, str) or not _CONTAINER_ID.fullmatch(container_id):
                    raise ValueError
                gate = ContainerCredentialGate(
                    self._vault, agent_id=self._agent_id, container_id=container_id,
                    expected_uid=self._uid, expected_gid=self._gid,
                    peer_belongs_to_container=self._membership)
                secret = gate.resolve(peer_pid=pid, peer_uid=uid, peer_gid=gid,
                                      credential_id=credential_id, purpose=purpose)
                if not _pidfd_alive(pidfd):
                    raise ValueError
                if len(secret.encode("utf-8")) > 60_000:
                    raise ValueError
                response = {"ok": True, "secret": secret}
            finally:
                os.close(pidfd)
        except Exception:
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


class ContainerCredentialClient:
    """Client helper for the trusted agent entrypoint inside a container."""
    @staticmethod
    def get(credential_id: str, purpose: str, *,
            socket_path: str = SOCKET_IN_CONTAINER, timeout: float = 3.0) -> str:
        if not credential_id or not purpose:
            raise ValueError("Credential ID and purpose are required")
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(timeout)
            client.connect(socket_path)
            request = {"credential_id": credential_id, "purpose": purpose}
            client.sendall(json.dumps(request, separators=(",", ":")).encode() + b"\n")
            data = bytearray()
            while len(data) <= 65536:
                chunk = client.recv(65537 - len(data))
                if not chunk:
                    break
                data.extend(chunk)
                if b"\n" in data:
                    break
            response = json.loads(bytes(data).split(b"\n", 1)[0])
            if response.get("ok") is not True or not isinstance(response.get("secret"), str):
                raise ContainerCredentialBrokerError("Credential request denied")
            return response["secret"]
        except ContainerCredentialBrokerError:
            raise
        except Exception as exc:
            raise ContainerCredentialBrokerError("Credential broker unavailable") from exc
        finally:
            client.close()
