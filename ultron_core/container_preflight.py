"""Fail-closed host preflight for the Linux container credential bridge."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


class ContainerPreflightError(RuntimeError):
    """The host cannot safely support the configured credential bridge."""


@dataclass(frozen=True)
class ContainerPreflightReport:
    supported: bool
    checks: tuple[str, ...]
    failures: tuple[str, ...]
    cgroup_driver: str | None = None
    cgroup_version: str | None = None


def inspect_container_credential_host(
    *,
    docker_executable: str = "docker",
    proc_root: str | Path = "/proc",
    platform_name: str | None = None,
    runner: Callable[..., Any] = subprocess.run,
) -> ContainerPreflightReport:
    """Inspect Linux IPC/process support and Docker daemon cgroup configuration.

    The injected runner is intended for tests. Docker output is parsed as data and
    never copied into the report; diagnostics deliberately avoid host-sensitive text.
    """
    checks: list[str] = []
    failures: list[str] = []
    platform_value = platform_name if platform_name is not None else sys.platform

    if platform_value != "linux":
        failures.append("linux_required")
    else:
        checks.append("linux")

    if not hasattr(socket, "SO_PEERCRED"):
        failures.append("so_peercred_unavailable")
    else:
        checks.append("so_peercred")

    if not hasattr(os, "pidfd_open"):
        failures.append("pidfd_unavailable")
    else:
        checks.append("pidfd")

    proc_path = Path(proc_root)
    try:
        if not (proc_path / "self" / "cgroup").is_file():
            raise OSError
        (proc_path / "self" / "cgroup").read_text(encoding="ascii")
        checks.append("proc_cgroup_readable")
    except (OSError, UnicodeError):
        failures.append("proc_cgroup_unavailable")

    cgroup_driver = None
    cgroup_version = None
    try:
        result = runner(
            [docker_executable, "info", "--format", "{{json .}}"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
            check=False,
            shell=False,
            close_fds=True,
        )
        if getattr(result, "returncode", 1) != 0:
            raise ValueError
        info = json.loads(getattr(result, "stdout", "") or "")
        if not isinstance(info, dict):
            raise ValueError
        cgroup_driver = info.get("CgroupDriver")
        cgroup_version = str(info.get("CgroupVersion", ""))
        if cgroup_driver not in ("systemd", "cgroupfs"):
            failures.append("unsupported_cgroup_driver")
        else:
            checks.append("docker_cgroup_driver")
        if cgroup_version not in ("1", "2"):
            failures.append("unsupported_cgroup_version")
        else:
            checks.append("docker_cgroup_version")
        security_options = info.get("SecurityOptions", [])
        if not isinstance(security_options, list):
            raise ValueError
        normalized = " ".join(str(item).lower() for item in security_options)
        if "rootless" in normalized:
            failures.append("rootless_docker_unsupported")
        elif "userns" in normalized:
            failures.append("user_namespace_remapping_unsupported")
        else:
            checks.append("docker_security_mode")
    except Exception:
        if not any(x in failures for x in (
            "unsupported_cgroup_driver", "unsupported_cgroup_version",
            "rootless_docker_unsupported", "user_namespace_remapping_unsupported",
        )):
            failures.append("docker_info_unavailable")

    return ContainerPreflightReport(
        supported=not failures,
        checks=tuple(checks),
        failures=tuple(dict.fromkeys(failures)),
        cgroup_driver=cgroup_driver if isinstance(cgroup_driver, str) else None,
        cgroup_version=cgroup_version if cgroup_version in ("1", "2") else None,
    )


def require_container_credential_host(**kwargs: Any) -> ContainerPreflightReport:
    """Raise unless every required host check passes."""
    report = inspect_container_credential_host(**kwargs)
    if not report.supported:
        raise ContainerPreflightError(
            "Container credential host preflight failed: " + ", ".join(report.failures)
        )
    return report
