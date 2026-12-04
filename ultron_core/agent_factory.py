"""Safe Agent Factory for registering agents from trusted runtime adapters.

This factory never imports or executes skill code. Adapters must be supplied by
the application after independent review and registration.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Any, Mapping
from .models import AgentRegistration
from .orchestrator import SupremeAgentCore


_AGENT_ID = re.compile(r"^[a-z][a-z0-9_-]{2,63}$")


@dataclass(frozen=True)
class AgentBlueprint:
    agent_id: str
    display_name: str
    adapter_key: str
    capabilities: frozenset[str]
    enabled: bool = True


class AgentFactory:
    def __init__(self, core: SupremeAgentCore, *,
                 trusted_adapters: Mapping[str, Any],
                 adapter_capabilities: Mapping[str, frozenset[str]]) -> None:
        self._core = core
        self._adapters = dict(trusted_adapters)
        self._capabilities = dict(adapter_capabilities)
        if set(self._adapters) != set(self._capabilities):
            raise ValueError("Every trusted adapter must have an explicit capability declaration")
        for key, adapter in self._adapters.items():
            if not key or not callable(getattr(adapter, "run", None)):
                raise ValueError(f"Trusted adapter {key!r} must expose run(payload)")

    def create(self, blueprint: AgentBlueprint) -> AgentRegistration:
        if not _AGENT_ID.fullmatch(blueprint.agent_id):
            raise ValueError("agent_id must be 3-64 lowercase letters, digits, '_' or '-'")
        if not blueprint.display_name.strip():
            raise ValueError("display_name is required")
        if blueprint.adapter_key not in self._adapters:
            raise PermissionError("Requested adapter is not in the trusted adapter catalog")
        adapter = self._adapters[blueprint.adapter_key]
        bound_agent_id = getattr(adapter, "bound_agent_id", None)
        if bound_agent_id is not None and bound_agent_id != blueprint.agent_id:
            raise PermissionError("Adapter is bound to a different agent identity")
        allowed = self._capabilities[blueprint.adapter_key]
        if not blueprint.capabilities or not blueprint.capabilities <= allowed:
            raise PermissionError("Agent requested capabilities outside its adapter grant")
        registration = AgentRegistration(
            agent_id=blueprint.agent_id,
            display_name=blueprint.display_name.strip(),
            workspace_id=f"agent:{blueprint.agent_id}",
            capabilities=blueprint.capabilities,
            adapter=self._adapters[blueprint.adapter_key],
            enabled=blueprint.enabled,
        )
        self._core.register_agent(registration)
        return registration
