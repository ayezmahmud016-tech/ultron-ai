"""Bind a trusted Docker supervisor to one registered agent and workspace."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping


class DockerAgentAdapter:
    """Legacy run(payload) adapter backed by one fixed container identity.

    Construct this adapter in trusted deployment bootstrap code. The agent ID,
    workspace and Docker supervisor are immutable bindings; task payloads cannot
    choose any of them. This adapter intentionally receives no in-process vault
    or workspace handle. Container credential IPC is a separate, not-yet-enabled
    integration.
    """

    def __init__(self, agent_id: str, supervisor: Any, *,
                 workspace_root: str | Path, workspace_path: str | Path | None = None) -> None:
        if not isinstance(agent_id, str) or not agent_id or any(
            ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-"
            for ch in agent_id
        ):
            raise ValueError("Invalid agent ID")
        if not callable(getattr(supervisor, "run", None)):
            raise TypeError("Container supervisor must expose run(agent_id, workspace_path, payload)")
        root = Path(workspace_root).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Workspace root must be a directory")
        path = Path(workspace_path) if workspace_path is not None else root / agent_id
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        resolved = path.resolve(strict=True)
        if resolved.parent != root or resolved.name != agent_id or path.is_symlink():
            raise ValueError("Agent workspace must be a direct, non-symlink child named for the agent")
        self._agent_id = agent_id
        self._workspace_path = resolved
        self._supervisor = supervisor

    @property
    def bound_agent_id(self) -> str:
        return self._agent_id

    def run(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        if not isinstance(payload, Mapping):
            raise TypeError("Agent payload must be a mapping")
        result = self._supervisor.run(
            agent_id=self._agent_id,
            workspace_path=self._workspace_path,
            payload=dict(payload),
        )
        if not isinstance(result, Mapping):
            raise TypeError("Container supervisor must return a mapping")
        return dict(result)
