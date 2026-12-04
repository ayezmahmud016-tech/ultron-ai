"""Default-deny authorization and approval policy."""
from __future__ import annotations
from .models import Action, AgentRegistration, Task, WorkspaceGrant

SENSITIVE_ACTIONS = frozenset({
    Action.SEND, Action.PUBLISH, Action.DELETE, Action.PURCHASE,
    Action.ACCOUNT_CHANGE, Action.PAYMENT,
})

class PolicyError(PermissionError):
    """Raised when a task violates the security policy."""

def requires_approval(action: Action) -> bool:
    return action in SENSITIVE_ACTIONS

def authorize_workspace_access(
    agent: AgentRegistration,
    requested_workspace_id: str,
    operation: str,
    grants: tuple[WorkspaceGrant, ...],
    now_epoch: int,
) -> None:
    if not agent.enabled:
        raise PolicyError(f"Agent {agent.agent_id!r} is disabled.")
    if requested_workspace_id == agent.workspace_id:
        return
    for grant in grants:
        if (
            grant.source_agent_id == agent.agent_id
            and grant.target_workspace_id == requested_workspace_id
            and operation in grant.operations
            and (grant.expires_at_epoch is None or now_epoch < grant.expires_at_epoch)
        ):
            return
    raise PolicyError(
        f"Agent {agent.agent_id!r} has no {operation!r} grant for workspace "
        f"{requested_workspace_id!r}."
    )

def validate_task(agent: AgentRegistration, task: Task) -> None:
    if not agent.enabled:
        raise PolicyError(f"Agent {agent.agent_id!r} is disabled.")
    if task.agent_id != agent.agent_id:
        raise PolicyError("Task agent_id does not match the registered agent.")
    if task.workspace_id != agent.workspace_id:
        raise PolicyError("Task workspace must be the assigned agent's own workspace.")
    if task.capability not in agent.capabilities:
        raise PolicyError(f"Agent {agent.agent_id!r} lacks capability {task.capability!r}.")
    if task.action == Action.PAYMENT:
        raise PolicyError("Payment execution is disabled in this phase of ULTRON.")
