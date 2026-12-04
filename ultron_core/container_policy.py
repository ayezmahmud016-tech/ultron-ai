"""Generate restrictive Docker arguments for one agent execution container.

This module prepares policy; it does not launch Docker or claim a container is secure
unless the deployment actually applies these arguments on a hardened host.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import stat


@dataclass(frozen=True)
class ContainerLimits:
    cpu_millis: int = 500
    memory_mb: int = 512
    pids_limit: int = 64
    timeout_seconds: int = 60

    def __post_init__(self) -> None:
        if not 50 <= self.cpu_millis <= 8000:
            raise ValueError("cpu_millis must be between 50 and 8000")
        if not 64 <= self.memory_mb <= 16384:
            raise ValueError("memory_mb must be between 64 and 16384")
        if not 8 <= self.pids_limit <= 1024:
            raise ValueError("pids_limit must be between 8 and 1024")
        if not 1 <= self.timeout_seconds <= 3600:
            raise ValueError("timeout_seconds must be between 1 and 3600")


def docker_agent_args(*, image: str, workspace_path: str | Path,
                      limits: ContainerLimits = ContainerLimits(),
                      network_enabled: bool = False,
                      extra_read_only_mounts: tuple[str | Path, ...] = (),
                      credential_socket_path: str | Path | None = None) -> list[str]:
    """Return Docker CLI arguments; caller supplies command/image and runs Docker.

    The agent gets one dedicated writable workspace. Root filesystem and all
    additional mounts are read-only. Network is disabled by default.
    """
    if not image or image.startswith("-") or any(ch.isspace() for ch in image):
        raise ValueError("A valid pinned container image reference is required")
    workspace = Path(workspace_path).resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("Agent workspace must be an existing directory")
    workspace_text = str(workspace)
    if any(ch in workspace_text for ch in (":", ",", "\\n", "\\r")):
        raise ValueError("Workspace path contains unsupported Docker mount characters")

    args = [
        "--rm",
        "--init",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--user=65532:65532",
        f"--cpus={limits.cpu_millis / 1000:.3f}",
        f"--memory={limits.memory_mb}m",
        f"--memory-swap={limits.memory_mb}m",
        f"--pids-limit={limits.pids_limit}",
        "--ulimit=nofile=256:256",
        "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
        f"--mount=type=bind,src={workspace_text},dst=/workspace,rw",
        "--workdir=/workspace",
    ]
    for mount in extra_read_only_mounts:
        source = Path(mount).resolve(strict=True)
        if not source.is_file() and not source.is_dir():
            raise ValueError("Read-only mount source must exist")
        source_text = str(source)
        if any(ch in source_text for ch in (":", ",", "\\n", "\\r")):
            raise ValueError("Read-only mount path contains unsupported characters")
        args.append(f"--mount=type=bind,src={source_text},dst=/readonly/{source.name},readonly")
    if credential_socket_path is not None:
        socket_path = Path(credential_socket_path).resolve(strict=True)
        if not stat.S_ISSOCK(socket_path.stat().st_mode):
            raise ValueError("Credential broker mount must be a Unix socket")
        socket_text = str(socket_path)
        if any(ch in socket_text for ch in (":", ",", "\\n", "\\r")):
            raise ValueError("Credential socket path contains unsupported Docker mount characters")
        args.append(f"--mount=type=bind,src={socket_text},dst=/run/ultron/credentials.sock")
    args.append("--network=bridge" if network_enabled else "--network=none")
    args.append(image)
    return args
