"""Restricted per-agent execution context; secret values are fetched on demand."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any


class AgentCredentialAccess:
    """Credential facade permanently bound to one registered agent identity."""
    __slots__ = ("__vault", "__agent_id")

    def __init__(self, vault: Any, agent_id: str):
        self.__vault = vault
        self.__agent_id = agent_id

    def get(self, credential_id: str, purpose: str) -> str:
        """Resolve only a credential explicitly granted to this exact agent/purpose."""
        return self.__vault.resolve_for_agent(credential_id, self.__agent_id, purpose)


@dataclass(frozen=True)
class AgentExecutionContext:
    agent_id: str
    workspace: Any | None
    credentials: AgentCredentialAccess | None
