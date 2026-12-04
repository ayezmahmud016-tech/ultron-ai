"""Per-agent file workspaces with default-deny cross-agent access.

This module exposes a narrow file API; adapters should receive a WorkspaceHandle,
never the repository root or an unrestricted filesystem path.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import Callable

_AGENT_ID = re.compile(r"^[a-z][a-z0-9_-]{2,63}$")


class WorkspaceError(ValueError):
    pass


class WorkspaceManager:
    def __init__(self, root: str | Path, authorize: Callable[[str, str, str], None],
                 *, workspace_id: Callable[[str], str] | None = None,
                 max_file_bytes: int = 2_000_000) -> None:
        if max_file_bytes < 1 or max_file_bytes > 20_000_000:
            raise ValueError("max_file_bytes must be between 1 and 20 MB")
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._authorize = authorize
        self._workspace_id = workspace_id or (lambda agent_id: f"agent:{agent_id}")
        self._max_file_bytes = max_file_bytes

    def _agent_root(self, agent_id: str) -> Path:
        if not isinstance(agent_id, str) or not _AGENT_ID.fullmatch(agent_id):
            raise WorkspaceError("Invalid agent ID")
        path = self.root / agent_id
        path.mkdir(mode=0o700, exist_ok=True)
        resolved = path.resolve()
        if resolved.parent != self.root or path.is_symlink():
            raise WorkspaceError("Workspace path is not isolated under the configured root")
        return resolved

    @staticmethod
    def _relative_path(relative_path: str) -> PurePosixPath:
        if not isinstance(relative_path, str) or not relative_path or "\\" in relative_path:
            raise WorkspaceError("A safe relative POSIX path is required")
        path = PurePosixPath(relative_path)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise WorkspaceError("Workspace path traversal is not allowed")
        if any(part.startswith(".") for part in path.parts):
            raise WorkspaceError("Hidden/system paths are not allowed")
        return path

    def _target(self, agent_id: str, relative_path: str, *, create_parents: bool) -> Path:
        base = self._agent_root(agent_id)
        rel = self._relative_path(relative_path)
        target = base.joinpath(*rel.parts)
        parent = base
        for part in rel.parts[:-1]:
            parent = parent / part
            if parent.is_symlink():
                raise WorkspaceError("Symbolic links are not permitted in workspaces")
            if not parent.exists():
                if not create_parents:
                    break
                try:
                    parent.mkdir(mode=0o700)
                except FileExistsError:
                    pass
                if parent.is_symlink() or not parent.is_dir():
                    raise WorkspaceError("Workspace parent is not a safe directory")
        if target.is_symlink():
            raise WorkspaceError("Symbolic links are not permitted in workspaces")
        resolved_parent = parent.resolve()
        if resolved_parent != base and base not in resolved_parent.parents:
            raise WorkspaceError("Workspace path escaped its agent directory")
        return target

    def read_text(self, agent_id: str, relative_path: str) -> str:
        target = self._target(agent_id, relative_path, create_parents=False)
        self._authorize(agent_id, self._workspace_id(agent_id), "read")
        if not target.is_file():
            raise FileNotFoundError(relative_path)
        if target.stat().st_size > self._max_file_bytes:
            raise WorkspaceError("Workspace file exceeds configured size limit")
        return target.read_text(encoding="utf-8")

    def write_text(self, agent_id: str, relative_path: str, content: str) -> None:
        if not isinstance(content, str):
            raise WorkspaceError("Workspace content must be text")
        encoded = content.encode("utf-8")
        if len(encoded) > self._max_file_bytes:
            raise WorkspaceError("Workspace file exceeds configured size limit")
        target = self._target(agent_id, relative_path, create_parents=True)
        self._authorize(agent_id, self._workspace_id(agent_id), "write")
        fd, temp_name = tempfile.mkstemp(prefix=".ultron-", dir=target.parent)
        temp_path = Path(temp_name)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            # Re-check immediately before replacement; replace does not follow a
            # final symlink, and temp files are created inside the verified parent.
            if target.is_symlink():
                raise WorkspaceError("Symbolic links are not permitted in workspaces")
            os.replace(temp_path, target)
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def list_files(self, agent_id: str) -> tuple[str, ...]:
        base = self._agent_root(agent_id)
        self._authorize(agent_id, self._workspace_id(agent_id), "read")
        found: list[str] = []
        for path in base.rglob("*"):
            if path.is_symlink():
                raise WorkspaceError("Symbolic links are not permitted in workspaces")
            if path.is_file():
                relative = path.relative_to(base).as_posix()
                if any(part.startswith(".") for part in PurePosixPath(relative).parts):
                    continue
                found.append(relative)
        return tuple(sorted(found))

    def read_other(self, requesting_agent_id: str, target_agent_id: str,
                   relative_path: str) -> str:
        target = self._target(target_agent_id, relative_path, create_parents=False)
        self._authorize(requesting_agent_id, self._workspace_id(target_agent_id), "read")
        if not target.is_file():
            raise FileNotFoundError(relative_path)
        if target.stat().st_size > self._max_file_bytes:
            raise WorkspaceError("Workspace file exceeds configured size limit")
        return target.read_text(encoding="utf-8")

    def write_other(self, requesting_agent_id: str, target_agent_id: str,
                    relative_path: str, content: str) -> None:
        if not isinstance(content, str) or len(content.encode("utf-8")) > self._max_file_bytes:
            raise WorkspaceError("Workspace content is invalid or exceeds configured size limit")
        target = self._target(target_agent_id, relative_path, create_parents=True)
        self._authorize(requesting_agent_id, self._workspace_id(target_agent_id), "write")
        fd, temp_name = tempfile.mkstemp(prefix=".ultron-", dir=target.parent)
        temp_path = Path(temp_name)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(content.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            if target.is_symlink():
                raise WorkspaceError("Symbolic links are not permitted in workspaces")
            os.replace(temp_path, target)
        finally:
            temp_path.unlink(missing_ok=True)


class WorkspaceHandle:
    """Capability-limited facade bound to one agent identity."""

    def __init__(self, manager: WorkspaceManager, agent_id: str) -> None:
        self._manager = manager
        self._agent_id = agent_id
        manager._agent_root(agent_id)

    def read_text(self, relative_path: str) -> str:
        return self._manager.read_text(self._agent_id, relative_path)

    def write_text(self, relative_path: str, content: str) -> None:
        self._manager.write_text(self._agent_id, relative_path, content)

    def list_files(self) -> tuple[str, ...]:
        return self._manager.list_files(self._agent_id)
