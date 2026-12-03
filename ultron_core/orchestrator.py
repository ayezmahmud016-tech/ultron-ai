"""Deterministic Supreme Agent orchestration kernel; no live AI agents are created."""
from __future__ import annotations
from time import time
from typing import Any, Mapping
from uuid import uuid4
from .models import Action, AgentRegistration, Approval, Task, TaskResult, TaskStatus, WorkspaceGrant
from .policy import PolicyError, requires_approval, validate_task

class SupremeAgentCore:
    def __init__(self, store: Any | None = None) -> None:
        # Optional SQLiteStore write-through persistence. Agent adapters remain
        # runtime-only and must be re-registered after process restart.
        self._store = store
        self._agents: dict[str, AgentRegistration] = {}
        self._tasks: dict[str, Task] = {}
        self._results: dict[str, TaskResult] = {}
        self._approvals: dict[str, Approval] = {}
        self._grants: list[WorkspaceGrant] = []
        self._audit: list[dict[str, Any]] = []

    @property
    def audit_events(self) -> tuple[Mapping[str, Any], ...]:
        return tuple(dict(event) for event in self._audit)

    def register_agent(self, registration: AgentRegistration) -> None:
        if not registration.agent_id or not registration.workspace_id:
            raise ValueError("agent_id and workspace_id are required")
        if registration.agent_id in self._agents:
            raise ValueError(f"Agent {registration.agent_id!r} is already registered")
        self._agents[registration.agent_id] = registration
        if self._store is not None:
            self._store.register_agent(
                agent_id=registration.agent_id,
                display_name=registration.display_name,
                workspace_id=registration.workspace_id,
                capabilities=registration.capabilities,
                enabled=registration.enabled,
                created_at=int(time()),
            )
        self._record("agent_registered", agent_id=registration.agent_id)

    def add_workspace_grant(self, grant: WorkspaceGrant) -> None:
        if not grant.operations or not grant.operations <= {"read", "write"}:
            raise ValueError("Workspace grants may contain only read and/or write")
        if grant.source_agent_id not in self._agents:
            raise ValueError("Grant source agent is not registered")
        self._grants.append(grant)
        if self._store is not None:
            self._store.save_grant(grant, created_at=int(time()))
        self._record("workspace_grant_added", grant_id=grant.grant_id,
                     source_agent_id=grant.source_agent_id,
                     target_workspace_id=grant.target_workspace_id)

    def create_task(self, *, owner_request_id: str, agent_id: str, capability: str,
                    action: Action, input_data: Mapping[str, Any]) -> Task:
        agent = self._get_agent(agent_id)
        task = Task(str(uuid4()), owner_request_id, agent_id, capability, action,
                    dict(input_data), agent.workspace_id)
        validate_task(agent, task)
        if requires_approval(action):
            task.status = TaskStatus.AWAITING_APPROVAL
            task.approval_id = str(uuid4())
        self._tasks[task.task_id] = task
        if self._store is not None:
            now = int(time())
            self._store.save_task(task, created_at=now, updated_at=now)
        self._record("task_created", task_id=task.task_id, agent_id=agent_id,
                     status=task.status.value, action=action.value)
        return task

    def record_approval(self, approval: Approval) -> None:
        task = self._get_task(approval.task_id)
        if task.status != TaskStatus.AWAITING_APPROVAL:
            raise ValueError("Task is not awaiting approval")
        if approval.approval_id != task.approval_id:
            raise PolicyError("Approval ID does not match this task")
        self._approvals[task.task_id] = approval
        if self._store is not None:
            self._store.save_approval(approval, created_at=int(time()))
        self._record("approval_recorded", task_id=task.task_id,
                     approved=approval.approved, approved_by=approval.approved_by)
        if not approval.approved:
            task.status = TaskStatus.CANCELLED
        if self._store is not None:
            self._store.save_task(task, created_at=int(time()), updated_at=int(time()))

    def dispatch(self, task_id: str) -> TaskResult:
        task = self._get_task(task_id)
        agent = self._get_agent(task.agent_id)
        validate_task(agent, task)
        if task.status == TaskStatus.AWAITING_APPROVAL:
            approval = self._approvals.get(task_id)
            if approval is None:
                raise PolicyError("Owner approval is required before dispatch")
            if not approval.approved:
                raise PolicyError("Task was not approved")
        elif task.status != TaskStatus.PLANNED:
            raise ValueError(f"Task cannot be dispatched from {task.status.value}")

        task.status = TaskStatus.RUNNING
        if self._store is not None:
            self._store.save_task(task, created_at=int(time()), updated_at=int(time()))
        self._record("task_dispatched", task_id=task_id, agent_id=agent.agent_id)
        try:
            raw = agent.adapter.run(dict(task.input_data))
            if not isinstance(raw, Mapping):
                raise TypeError("Agent adapter must return a mapping")
            result = TaskResult(task_id, agent.agent_id, bool(raw.get("success", True)),
                                dict(raw.get("output", raw)), raw.get("error"))
            task.status = TaskStatus.COMPLETED if result.success else TaskStatus.FAILED
        except Exception as exc:
            result = TaskResult(task_id, agent.agent_id, False, {}, error=str(exc))
            task.status = TaskStatus.FAILED
        self._results[task_id] = result
        if self._store is not None:
            now = int(time())
            self._store.save_result(result, created_at=now)
            self._store.save_task(task, created_at=now, updated_at=now)
        self._record("task_finished", task_id=task_id, agent_id=agent.agent_id,
                     status=task.status.value, success=result.success)
        return result

    def get_task(self, task_id: str) -> Task:
        return self._get_task(task_id)

    def get_result(self, task_id: str) -> TaskResult | None:
        return self._results.get(task_id)

    def authorize_workspace_access(self, agent_id: str, target_workspace_id: str,
                                   operation: str, now_epoch: int | None = None) -> None:
        from .policy import authorize_workspace_access
        agent = self._get_agent(agent_id)
        authorize_workspace_access(agent, target_workspace_id, operation,
                                   tuple(self._grants), int(time()) if now_epoch is None else now_epoch)
        self._record("workspace_access_allowed", agent_id=agent_id,
                     workspace_id=target_workspace_id, operation=operation)

    def _get_agent(self, agent_id: str) -> AgentRegistration:
        try:
            return self._agents[agent_id]
        except KeyError as exc:
            raise KeyError(f"Unknown agent: {agent_id}") from exc

    def _get_task(self, task_id: str) -> Task:
        try:
            return self._tasks[task_id]
        except KeyError as exc:
            raise KeyError(f"Unknown task: {task_id}") from exc

    def _record(self, event_type: str, **fields: Any) -> None:
        # Metadata only: task inputs and credentials are deliberately excluded.
        timestamp = int(time())
        self._audit.append({"event": event_type, "timestamp": timestamp, **fields})
        if self._store is not None:
            self._store.append_audit(event_type, timestamp, fields)
