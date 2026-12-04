"""Fail-closed authorization gate for a future per-container credential transport.

A trusted host-side transport must obtain SO_PEERCRED identity and supply a verifier
that proves the peer PID belongs to the expected container. No verifier means denial.
"""
from __future__ import annotations
from typing import Any, Callable


class ContainerCredentialDenied(PermissionError):
    """Container identity or credential scope could not be verified."""


class ContainerCredentialGate:
    """Bind credential resolution to one agent, container, and OS identity."""

    def __init__(self, vault: Any, *, agent_id: str, container_id: str,
                 expected_uid: int, expected_gid: int,
                 peer_belongs_to_container: Callable[[int, str], bool] | None) -> None:
        if not agent_id or not container_id:
            raise ValueError("Agent and container identities are required")
        if type(expected_uid) is not int or expected_uid < 0:
            raise ValueError("expected_uid must be a non-negative integer")
        if type(expected_gid) is not int or expected_gid < 0:
            raise ValueError("expected_gid must be a non-negative integer")
        if not callable(peer_belongs_to_container):
            raise ValueError("A trusted container-membership verifier is required")
        if not callable(getattr(vault, "resolve_for_agent", None)):
            raise TypeError("A compatible credential vault is required")
        self._vault = vault
        self._agent_id = agent_id
        self._container_id = container_id
        self._uid = expected_uid
        self._gid = expected_gid
        self._verify_membership = peer_belongs_to_container

    def resolve(self, *, peer_pid: int, peer_uid: int, peer_gid: int,
                credential_id: str, purpose: str) -> str:
        """Resolve only after OS identity and container membership both pass."""
        if (type(peer_pid) is not int or peer_pid <= 1
                or peer_uid != self._uid or peer_gid != self._gid):
            raise ContainerCredentialDenied("Container credential request denied")
        try:
            belongs = self._verify_membership(peer_pid, self._container_id)
        except Exception as exc:
            raise ContainerCredentialDenied("Container credential request denied") from exc
        if belongs is not True:
            raise ContainerCredentialDenied("Container credential request denied")
        try:
            return self._vault.resolve_for_agent(
                credential_id, self._agent_id, purpose)
        except Exception as exc:
            raise ContainerCredentialDenied("Container credential request denied") from exc
