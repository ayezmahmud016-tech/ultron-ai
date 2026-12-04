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
        self._used_approval_nonces: set[str] = set()
        self._grants: list[WorkspaceGrant] = []
        self._workspace_manager: Any | None = None
        self._credential_vault: Any | None = None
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


    def record_approval_token(self, token: str, signer: Any) -> None:
        """Verify and consume a signed owner approval token exactly once.

        The caller must authenticate the owner before issuing this token.
        """
        from .approval_tokens import ApprovalTokenError
        claims = signer.verify(token)
        task = self._get_task(claims.task_id)
        if task.status != TaskStatus.AWAITING_APPROVAL:
            raise PolicyError("Task is not awaiting approval")
        if claims.approval_id != task.approval_id:
            raise PolicyError("Approval token does not match this task")
        if self._store is not None:
            consumed = self._store.consume_approval_nonce(
                claims.nonce, claims.task_id, int(time())
            )
        else:
            consumed = claims.nonce not in self._used_approval_nonces
            if consumed:
                self._used_approval_nonces.add(claims.nonce)
        if not consumed:
            raise ApprovalTokenError("Approval token has already been used")
        self.record_approval(Approval(
            approval_id=claims.approval_id,
            task_id=claims.task_id,
            approved=claims.approved,
            approved_by=claims.subject,
        ))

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

        worker_id = f"inline-{uuid4()}"
        if self._store is not None:
            if not self._store.claim_task(task_id, worker_id, lease_seconds=120):
                raise PolicyError("Task is already claimed or is not eligible for dispatch")
        task.status = TaskStatus.RUNNING
        if self._store is not None:
            self._store.save_task(task, created_at=int(time()), updated_at=int(time()))
        self._record("task_dispatched", task_id=task_id, agent_id=agent.agent_id)
        try:
            contextual_runner = getattr(agent.adapter, "run_with_context", None)
            if callable(contextual_runner):
                import inspect
                from .execution_context import AgentCredentialAccess, AgentExecutionContext
                from .workspace import WorkspaceHandle
                workspace = (WorkspaceHandle(self._workspace_manager, agent.agent_id)
                             if self._workspace_manager is not None else None)
                credentials = (AgentCredentialAccess(self._credential_vault, agent.agent_id)
                               if self._credential_vault is not None else None)
                context = AgentExecutionContext(agent.agent_id, workspace, credentials)
                parameters = inspect.signature(contextual_runner).parameters
                accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD
                                     for p in parameters.values())
                kwargs = {}
                if "context" in parameters or accepts_kwargs:
                    kwargs["context"] = context
                if "workspace" in parameters or accepts_kwargs:
                    if workspace is not None:
                        kwargs["workspace"] = workspace
                if "credentials" in parameters or accepts_kwargs:
                    if credentials is not None:
                        kwargs["credentials"] = credentials
                raw = contextual_runner(dict(task.input_data), **kwargs)
            else:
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
            self._store.release_task_lease(task_id, worker_id)
        self._record("task_finished", task_id=task_id, agent_id=agent.agent_id,
                     status=task.status.value, success=result.success)
        return result


    @property
    def persistence_enabled(self) -> bool:
        """Whether this core uses durable SQLite task/lease persistence."""
        return self._store is not None

    def queue_health(self) -> Mapping[str, Any]:
        """Return safe queue counters from the configured persistence store."""
        if self._store is None:
            raise RuntimeError("Queue health requires a persistence store")
        return self._store.queue_snapshot()

    def list_ready_task_ids(self, limit: int = 100) -> tuple[str, ...]:
        """Return in-memory tasks eligible for dispatch, oldest insertion first."""
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        ready = []
        for task_id, task in self._tasks.items():
            if task.status == TaskStatus.PLANNED:
                ready.append(task_id)
            elif (task.status == TaskStatus.AWAITING_APPROVAL
                  and (approval := self._approvals.get(task_id)) is not None
                  and approval.approved):
                ready.append(task_id)
            if len(ready) >= limit:
                break
        return tuple(ready)

    def list_agents(self) -> tuple[Mapping[str, Any], ...]:
        """Return safe agent metadata; adapters and private data are never exposed."""
        return tuple({
            "agent_id": agent.agent_id,
            "display_name": agent.display_name,
            "workspace_id": agent.workspace_id,
            "capabilities": sorted(agent.capabilities),
            "enabled": agent.enabled,
        } for agent in self._agents.values())

    def get_task(self, task_id: str) -> Task:
        return self._get_task(task_id)

    def get_result(self, task_id: str) -> TaskResult | None:
        return self._results.get(task_id)


    def restore_pending_state(self, limit: int = 1000) -> int:
        """Rehydrate only safe-to-resume tasks after agents are re-registered.

        Running tasks are intentionally not replayed: an interrupted external
        action may already have happened, so it requires manual reconciliation.
        """
        if self._store is None:
            raise RuntimeError("A persistence store is required for recovery")
        restored = 0
        for item in self._store.list_workspace_grants():
            grant = WorkspaceGrant(
                grant_id=item["grant_id"],
                source_agent_id=item["source_agent_id"],
                target_workspace_id=item["target_workspace_id"],
                operations=frozenset(item["operations"]),
                expires_at_epoch=item["expires_at_epoch"],
            )
            if grant.source_agent_id in self._agents and not any(
                existing.grant_id == grant.grant_id for existing in self._grants
            ):
                self._grants.append(grant)

        for item in self._store.list_pending_task_records(limit=limit):
            if item["task_id"] in self._tasks:
                continue
            agent = self._get_agent(item["agent_id"])
            if item["workspace_id"] != agent.workspace_id:
                self._record("task_recovery_rejected", task_id=item["task_id"],
                             reason="workspace_mismatch")
                continue
            task = Task(
                task_id=item["task_id"],
                owner_request_id=item["owner_request_id"],
                agent_id=item["agent_id"],
                capability=item["capability"],
                action=Action(item["action"]),
                input_data=item["input"],
                workspace_id=item["workspace_id"],
                status=TaskStatus(item["status"]),
                approval_id=item["approval_id"],
            )
            validate_task(agent, task)
            self._tasks[task.task_id] = task
            approval_record = self._store.get_approval_record(task.task_id)
            if approval_record is not None:
                self._approvals[task.task_id] = Approval(
                    approval_id=approval_record["approval_id"],
                    task_id=approval_record["task_id"],
                    approved=approval_record["approved"],
                    approved_by=approval_record["approved_by"],
                )
            self._record("task_recovered", task_id=task.task_id,
                         status=task.status.value)
            restored += 1
        return restored

    def list_workspace_grants(self) -> tuple[Mapping[str, Any], ...]:
        """Return current scoped workspace grants without exposing private data."""
        if self._store is not None:
            records = self._store.list_workspace_grants()
        else:
            records = [{
                "grant_id": grant.grant_id,
                "source_agent_id": grant.source_agent_id,
                "target_workspace_id": grant.target_workspace_id,
                "operations": sorted(grant.operations),
                "expires_at_epoch": grant.expires_at_epoch,
            } for grant in self._grants]
        return tuple(dict(item) for item in records)

    def revoke_workspace_grant(self, grant_id: str) -> bool:
        """Revoke a grant in memory and persistence immediately."""
        before = len(self._grants)
        self._grants = [grant for grant in self._grants if grant.grant_id != grant_id]
        removed = len(self._grants) != before
        if self._store is not None:
            removed = self._store.revoke_workspace_grant(grant_id) or removed
        if removed:
            self._record("workspace_grant_revoked", grant_id=grant_id)
        return removed

    def configure_credential_vault(self, vault: Any) -> None:
        """Attach a trusted vault; adapters receive identity-bound access only."""
        if not callable(getattr(vault, "resolve_for_agent", None)):
            raise TypeError("Credential vault must expose resolve_for_agent")
        self._credential_vault = vault

    def create_workspace_manager(self, root: str, *, max_file_bytes: int = 2_000_000):
        """Create a file workspace manager bound to this core's grant policy."""
        from .workspace import WorkspaceManager
        manager = WorkspaceManager(
            root, self.authorize_workspace_access,
            workspace_id=lambda agent_id: self._get_agent(agent_id).workspace_id,
            max_file_bytes=max_file_bytes,
        )
        self._workspace_manager = manager
        return manager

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
