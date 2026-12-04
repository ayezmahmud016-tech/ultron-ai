"""Trusted deployment-side Docker runner for per-agent containers.

Only deployment configuration may construct this runner. It never uses a shell,
never accepts an image/command from task data, and requires digest-pinned images.
The Docker daemon remains a highly privileged host control plane.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Mapping, Sequence

from .container_policy import ContainerLimits, docker_agent_args
from .container_credential_broker import ContainerUnixCredentialBroker, linux_cgroup_peer_verifier
from .container_preflight import require_container_credential_host


class ContainerExecutionError(RuntimeError):
    """Container execution failed without returning potentially sensitive output."""


class DockerExecutionSupervisor:
    def __init__(self, *, image: str, command: Sequence[str],
                 workspace_root: str | Path, docker_executable: str = "docker",
                 limits: ContainerLimits = ContainerLimits(),
                 network_enabled: bool = False,
                 max_payload_bytes: int = 1_000_000,
                 max_result_bytes: int = 1_000_000,
                 credential_vault: Any | None = None,
                 credential_preflight_runner: Any | None = None) -> None:
        if "@sha256:" not in image or len(image.rsplit("@sha256:", 1)[-1]) != 64:
            raise ValueError("Container image must be pinned by a SHA-256 digest")
        digest = image.rsplit("@sha256:", 1)[-1]
        if any(ch not in "0123456789abcdef" for ch in digest.lower()):
            raise ValueError("Container image digest must be hexadecimal")
        if not command or any(not isinstance(part, str) or not part or "\x00" in part for part in command):
            raise ValueError("A fixed, non-empty container command is required")
        if not docker_executable or "\x00" in docker_executable:
            raise ValueError("Invalid Docker executable")
        if not 1 <= max_payload_bytes <= 10_000_000 or not 1 <= max_result_bytes <= 10_000_000:
            raise ValueError("Payload/result limits must be between 1 and 10000000")
        self._image = image
        self._command = tuple(command)
        self._workspace_root = Path(workspace_root).resolve(strict=True)
        if not self._workspace_root.is_dir():
            raise ValueError("workspace_root must be a directory")
        self._docker = docker_executable
        self._limits = limits
        self._network = network_enabled
        self._max_payload = max_payload_bytes
        self._max_result = max_result_bytes
        self._credential_vault = credential_vault
        self._credential_preflight_runner = credential_preflight_runner or subprocess.run
        self._credential_preflight_report = None

    def run(self, *, agent_id: str, workspace_path: str | Path,
            payload: Mapping[str, Any]) -> Mapping[str, Any]:
        if not agent_id or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-" for ch in agent_id):
            raise ValueError("Invalid agent ID")
        workspace = Path(workspace_path).resolve(strict=True)
        if self._workspace_root not in workspace.parents or not workspace.is_dir():
            raise ValueError("Agent workspace must be a child directory of workspace_root")
        try:
            payload_bytes = json.dumps(dict(payload), ensure_ascii=False,
                                       separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ContainerExecutionError("Task payload must be JSON serializable") from exc
        if len(payload_bytes) > self._max_payload:
            raise ContainerExecutionError("Task payload exceeded the configured size limit")

        if self._credential_vault is not None and self._credential_preflight_report is None:
            self._credential_preflight_report = require_container_credential_host(
                docker_executable=self._docker,
                runner=self._credential_preflight_runner,
            )

        with tempfile.TemporaryDirectory(prefix="ultron-docker-") as temp_dir:
            cidfile = str(Path(temp_dir) / "container.id")
            socket_path = str(Path(temp_dir) / "credentials.sock")
            broker = None
            process: subprocess.Popen | None = None
            output_chunks: list[bytes] = []
            output_size = 0
            output_overflow = threading.Event()

            def drain_stdout() -> None:
                nonlocal output_size
                assert process is not None and process.stdout is not None
                while True:
                    chunk = process.stdout.read(65536)
                    if not chunk:
                        return
                    output_size += len(chunk)
                    if output_size > self._max_result:
                        output_overflow.set()
                        try:
                            process.kill()
                        except OSError:
                            pass
                        return
                    output_chunks.append(chunk)

            try:
                if self._credential_vault is not None:
                    broker = ContainerUnixCredentialBroker(
                        self._credential_vault, socket_path, agent_id=agent_id,
                        container_id_provider=lambda: (
                            Path(cidfile).read_text(encoding="ascii").strip()
                            if Path(cidfile).is_file() else None
                        ),
                    )
                    broker.start()
                args = docker_agent_args(
                    image=self._image, workspace_path=workspace, limits=self._limits,
                    network_enabled=self._network,
                    credential_socket_path=socket_path if broker is not None else None)
                command = [self._docker, "run", "--cidfile", cidfile,
                           "--log-driver=none", *args, *self._command]
                process = subprocess.Popen(
                    command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, shell=False, close_fds=True)
                reader = threading.Thread(target=drain_stdout, name="ultron-container-output",
                                          daemon=True)
                reader.start()
                assert process.stdin is not None
                process.stdin.write(payload_bytes + b"\n")
                process.stdin.close()
                try:
                    process.wait(timeout=self._limits.timeout_seconds)
                except subprocess.TimeoutExpired as exc:
                    process.kill()
                    process.wait(timeout=2)
                    reader.join(timeout=2)
                    self._stop_container(cidfile)
                    raise ContainerExecutionError(
                        "Agent container exceeded its wall-clock timeout") from exc
                reader.join(timeout=2)
                if reader.is_alive():
                    process.kill()
                    self._stop_container(cidfile)
                    raise ContainerExecutionError("Agent output stream did not close")
            except ContainerExecutionError:
                raise
            except OSError as exc:
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait(timeout=2)
                self._stop_container(cidfile)
                raise ContainerExecutionError("Docker execution could not be started") from exc
            finally:
                if broker is not None:
                    broker.close()

            if output_overflow.is_set():
                self._stop_container(cidfile)
                raise ContainerExecutionError("Agent container result exceeded the configured size limit")
            if process is None or process.returncode != 0:
                self._stop_container(cidfile)
                raise ContainerExecutionError("Agent container exited unsuccessfully")
            stdout = b"".join(output_chunks)
            try:
                result = json.loads(stdout.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ContainerExecutionError("Agent container returned invalid JSON") from exc
            if not isinstance(result, dict):
                raise ContainerExecutionError("Agent container result must be a JSON object")
            return result

    def _stop_container(self, cidfile: str) -> None:
        try:
            container_id = Path(cidfile).read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            return
        if not container_id or any(ch not in "0123456789abcdef" for ch in container_id.lower()):
            return
        try:
            subprocess.run([self._docker, "kill", container_id],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, check=False,
                           shell=False, close_fds=True)
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            subprocess.run([self._docker, "rm", "--force", container_id],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, check=False,
                           shell=False, close_fds=True)
        except (OSError, subprocess.TimeoutExpired):
            pass
