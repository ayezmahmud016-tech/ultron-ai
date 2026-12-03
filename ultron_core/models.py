"""Typed data contracts for the ULTRON orchestration kernel."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

class Action(str, Enum):
    READ = "read"
    WRITE = "write"
    SEND = "send"
    PUBLISH = "publish"
    DELETE = "delete"
    PURCHASE = "purchase"
    ACCOUNT_CHANGE = "account_change"
    PAYMENT = "payment"

class TaskStatus(str, Enum):
    PLANNED = "planned"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

@dataclass(frozen=True)
class WorkspaceGrant:
    grant_id: str
    source_agent_id: str
    target_workspace_id: str
    operations: frozenset[str]
    expires_at_epoch: int | None = None

@dataclass(frozen=True)
class AgentRegistration:
    agent_id: str
    display_name: str
    workspace_id: str
    capabilities: frozenset[str]
    adapter: Any = field(repr=False, compare=False)
    enabled: bool = True

@dataclass
class Task:
    task_id: str
    owner_request_id: str
    agent_id: str
    capability: str
    action: Action
    input_data: Mapping[str, Any]
    workspace_id: str
    status: TaskStatus = TaskStatus.PLANNED
    approval_id: str | None = None

@dataclass(frozen=True)
class Approval:
    approval_id: str
    task_id: str
    approved: bool
    approved_by: str

@dataclass(frozen=True)
class TaskResult:
    task_id: str
    agent_id: str
    success: bool
    output: Mapping[str, Any]
    error: str | None = None
