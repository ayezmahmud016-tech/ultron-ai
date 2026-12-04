"""PostgreSQL persistence adapter for ULTRON's private Supabase schema.

The adapter is intentionally opt-in. Set ULTRON_DATABASE_URL in the trusted backend
environment; the API derives the owner ID from its single-owner auth database unless
ULTRON_OWNER_ID is explicitly configured. Otherwise the API keeps SQLite.
Never place the connection URL in a client, repository, or task payload.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any, Mapping
from urllib.parse import urlsplit

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - exercised by configuration tests
    psycopg = None
    dict_row = None


class PostgresConfigurationError(ValueError):
    """Raised when the PostgreSQL backend is not safely configured."""


def _epoch(value: int | float | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(float(value), tz=timezone.utc)


def _timestamp(value: datetime | None) -> int | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp())


def validate_database_url(database_url: str) -> str:
    """Validate a PostgreSQL DSN without exposing its credentials in errors."""
    parsed = urlsplit(database_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise PostgresConfigurationError("ULTRON_DATABASE_URL must be a PostgreSQL URL")
    if parsed.username is None or parsed.password is None:
        raise PostgresConfigurationError("PostgreSQL URL must include backend credentials")
    if parsed.query and any(k.lower() in {"sslmode"} and v.lower() == "disable"
                             for k, v in (part.split("=", 1) for part in parsed.query.split("&") if "=" in part)):
        raise PostgresConfigurationError("PostgreSQL SSL must not be disabled")
    return database_url


class PostgresStore:
    """PostgreSQL implementation of the persistence contract used by SupremeAgentCore.

    The database role must be a dedicated least-privilege backend login with access
    only to the ultron schema. Do not use the Supabase service_role API key as a
    database password, and do not use the postgres superuser for production.
    """

    def __init__(self, database_url: str, owner_id: str, *, auth_subject: str | None = None,
                 connect_timeout: int = 10) -> None:
        self.database_url = validate_database_url(database_url)
        if not owner_id or len(owner_id) > 128:
            raise PostgresConfigurationError("ULTRON_OWNER_ID must be a non-empty stable identifier")
        if not 1 <= connect_timeout <= 60:
            raise PostgresConfigurationError("connect_timeout must be between 1 and 60 seconds")
        if psycopg is None:
            raise PostgresConfigurationError("Install the pinned psycopg[binary] dependency")
        self.owner_id = owner_id
        self.auth_subject = auth_subject
        if auth_subject is not None:
            from uuid import UUID
            try:
                self.auth_subject = str(UUID(auth_subject))
            except (ValueError, TypeError, AttributeError) as exc:
                raise PostgresConfigurationError("Supabase owner subject must be a UUID") from exc
        self.connect_timeout = connect_timeout
        try:
            self._initialize_owner()
        except psycopg.Error as exc:
            raise PostgresConfigurationError("PostgreSQL backend connection or schema check failed") from exc

    def _connect(self):
        return psycopg.connect(
            self.database_url,
            connect_timeout=self.connect_timeout,
            sslmode="require",
            row_factory=dict_row,
            application_name="ultron-api",
        )

    def _initialize_owner(self) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO ultron.owners(owner_id, auth_subject, status)
                   VALUES (%s, %s, 'active')
                   ON CONFLICT(owner_id) DO UPDATE
                     SET auth_subject = COALESCE(ultron.owners.auth_subject, EXCLUDED.auth_subject)
                   WHERE ultron.owners.auth_subject IS NULL
                      OR ultron.owners.auth_subject = EXCLUDED.auth_subject""",
                (self.owner_id, self.auth_subject),
            )
            if self.auth_subject is not None:
                row = db.execute(
                    "SELECT owner_id, auth_subject, status FROM ultron.owners WHERE owner_id=%s",
                    (self.owner_id,),
                ).fetchone()
                if row is None or row["auth_subject"] != self.auth_subject or row["status"] != "active":
                    raise PostgresConfigurationError("Supabase subject does not match the configured active owner")

    def register_agent(self, *, agent_id: str, display_name: str, workspace_id: str,
                       capabilities: set[str] | frozenset[str], enabled: bool,
                       created_at: int) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO ultron.agents
                   (agent_id, owner_id, display_name, role, workspace_id, capabilities, enabled)
                   VALUES (%s, %s, %s, 'specialist', %s, %s::jsonb, %s)
                   ON CONFLICT(agent_id) DO UPDATE SET
                     display_name=excluded.display_name,
                     workspace_id=excluded.workspace_id,
                     capabilities=excluded.capabilities,
                     enabled=excluded.enabled,
                     updated_at=now()
                   WHERE ultron.agents.owner_id=excluded.owner_id""",
                (agent_id, self.owner_id, display_name, workspace_id,
                 json.dumps(sorted(capabilities)), bool(enabled)),
            )
            db.execute(
                """INSERT INTO ultron.workspaces(workspace_id, owner_id, agent_id, label)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT(workspace_id) DO UPDATE SET
                     label=excluded.label, status='active'
                   WHERE ultron.workspaces.owner_id=excluded.owner_id
                     AND ultron.workspaces.agent_id=excluded.agent_id""",
                (workspace_id, self.owner_id, agent_id, display_name),
            )

    def save_task(self, task: Any, *, created_at: int, updated_at: int) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO ultron.tasks
                   (task_id, owner_id, owner_request_id, agent_id, workspace_id,
                    capability, action, status, input_data, approval_id, created_at, updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s)
                   ON CONFLICT(task_id) DO UPDATE SET
                     status=excluded.status, approval_id=excluded.approval_id,
                     updated_at=excluded.updated_at
                   WHERE ultron.tasks.owner_id=excluded.owner_id""",
                (task.task_id, self.owner_id, task.owner_request_id, task.agent_id,
                 task.workspace_id, task.capability, task.action.value, task.status.value,
                 json.dumps(dict(task.input_data)), task.approval_id,
                 _epoch(created_at), _epoch(updated_at)),
            )

    def save_approval(self, approval: Any, *, created_at: int) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO ultron.approvals
                   (approval_id, owner_id, task_id, approved, approved_by, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(task_id) DO UPDATE SET
                     approved=excluded.approved, approved_by=excluded.approved_by,
                     created_at=excluded.created_at
                   WHERE ultron.approvals.owner_id=excluded.owner_id""",
                (approval.approval_id, self.owner_id, approval.task_id,
                 bool(approval.approved), approval.approved_by, _epoch(created_at)),
            )

    def save_grant(self, grant: Any, *, created_at: int) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO ultron.workspace_grants
                   (grant_id, owner_id, source_agent_id, target_workspace_id,
                    operations, expires_at, created_at)
                   VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s)""",
                (grant.grant_id, self.owner_id, grant.source_agent_id,
                 grant.target_workspace_id, json.dumps(sorted(grant.operations)),
                 _epoch(grant.expires_at_epoch), _epoch(created_at)),
            )

    def save_result(self, result: Any, *, created_at: int) -> None:
        with self._connect() as db:
            db.execute(
                """INSERT INTO ultron.task_results
                   (task_id, owner_id, agent_id, success, output_data, error_summary, created_at)
                   VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s)
                   ON CONFLICT(task_id) DO UPDATE SET
                     success=excluded.success, output_data=excluded.output_data,
                     error_summary=excluded.error_summary
                   WHERE ultron.task_results.owner_id=excluded.owner_id""",
                (result.task_id, self.owner_id, result.agent_id, bool(result.success),
                 json.dumps(dict(result.output)), result.error, _epoch(created_at)),
            )

    def append_audit(self, event_type: str, timestamp: int, metadata: Mapping[str, Any]) -> None:
        forbidden = {"password", "secret", "token", "authorization", "api_key", "otp"}
        if forbidden.intersection(str(key).lower() for key in metadata):
            raise ValueError("Audit metadata contains a prohibited secret-like field")
        with self._connect() as db:
            db.execute(
                """INSERT INTO ultron.audit_events
                   (owner_id, actor_type, event_type, metadata, created_at)
                   VALUES (%s,'system',%s,%s::jsonb,%s)""",
                (self.owner_id, event_type, json.dumps(dict(metadata)), _epoch(timestamp)),
            )

    def claim_task(self, task_id: str, worker_id: str, *, lease_seconds: int = 60,
                   now_epoch: int | None = None) -> bool:
        import time
        if not worker_id or not 1 <= lease_seconds <= 900:
            raise ValueError("worker_id and a lease between 1 and 900 seconds are required")
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        with self._connect() as db:
            claimed = db.execute(
                """UPDATE ultron.tasks t SET status='running', updated_at=%s
                   WHERE t.task_id=%s AND t.owner_id=%s
                     AND (t.status='planned' OR
                       (t.status='awaiting_approval' AND EXISTS (
                         SELECT 1 FROM ultron.approvals a
                         WHERE a.task_id=t.task_id AND a.owner_id=t.owner_id AND a.approved
                       )))
                   RETURNING t.task_id""",
                (_epoch(now), task_id, self.owner_id),
            ).fetchone()
            if claimed is None:
                return False
            db.execute(
                """INSERT INTO ultron.task_leases(task_id, owner_id, worker_id, acquired_at, expires_at)
                   VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT(task_id) DO UPDATE SET worker_id=excluded.worker_id,
                     acquired_at=excluded.acquired_at, expires_at=excluded.expires_at
                   WHERE ultron.task_leases.owner_id=excluded.owner_id""",
                (task_id, self.owner_id, worker_id, _epoch(now), _epoch(now + lease_seconds)),
            )
            return True

    def release_task_lease(self, task_id: str, worker_id: str) -> bool:
        with self._connect() as db:
            result = db.execute(
                "DELETE FROM ultron.task_leases WHERE task_id=%s AND owner_id=%s AND worker_id=%s",
                (task_id, self.owner_id, worker_id),
            )
            return result.rowcount == 1

    def list_expired_task_leases(self, *, now_epoch: int | None = None) -> list[dict[str, Any]]:
        import time
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        with self._connect() as db:
            rows = db.execute(
                """SELECT task_id, worker_id, acquired_at, expires_at FROM ultron.task_leases
                   WHERE owner_id=%s AND expires_at<=%s ORDER BY expires_at""",
                (self.owner_id, _epoch(now)),
            ).fetchall()
            return [{**row, "acquired_at": _timestamp(row["acquired_at"]),
                     "expires_at": _timestamp(row["expires_at"])} for row in rows]

    def consume_approval_nonce(self, nonce: str, task_id: str, consumed_at: int) -> bool:
        digest = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
        try:
            with self._connect() as db:
                db.execute(
                    """INSERT INTO ultron.approval_nonces(nonce_hash, owner_id, task_id, consumed_at)
                       VALUES (%s,%s,%s,%s)""",
                    (digest, self.owner_id, task_id, _epoch(consumed_at)),
                )
            return True
        except psycopg.errors.UniqueViolation:
            return False

    def get_task_record(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                """SELECT task_id,owner_request_id,agent_id,capability,action,input_data,
                          workspace_id,status,approval_id,created_at,updated_at
                   FROM ultron.tasks WHERE task_id=%s AND owner_id=%s""",
                (task_id, self.owner_id),
            ).fetchone()
            if row is None:
                return None
            return {**row, "input": row["input_data"],
                    "created_at": _timestamp(row["created_at"]),
                    "updated_at": _timestamp(row["updated_at"])}

    def list_pending_task_records(self, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as db:
            rows = db.execute(
                """SELECT task_id,owner_request_id,agent_id,capability,action,input_data,
                          workspace_id,status,approval_id,created_at,updated_at
                   FROM ultron.tasks WHERE owner_id=%s
                     AND status IN ('planned','awaiting_approval')
                   ORDER BY created_at LIMIT %s""",
                (self.owner_id, limit),
            ).fetchall()
            return [{**row, "input": row["input_data"],
                     "created_at": _timestamp(row["created_at"]),
                     "updated_at": _timestamp(row["updated_at"])} for row in rows]

    def revoke_workspace_grant(self, grant_id: str) -> bool:
        with self._connect() as db:
            result = db.execute(
                """UPDATE ultron.workspace_grants SET revoked_at=now()
                   WHERE grant_id=%s AND owner_id=%s AND revoked_at IS NULL""",
                (grant_id, self.owner_id),
            )
            return result.rowcount == 1

    def list_workspace_grants(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT grant_id,source_agent_id,target_workspace_id,operations,expires_at
                   FROM ultron.workspace_grants WHERE owner_id=%s AND revoked_at IS NULL
                   ORDER BY created_at""",
                (self.owner_id,),
            ).fetchall()
            return [{**row, "operations": list(row["operations"]),
                     "expires_at_epoch": _timestamp(row["expires_at"])} for row in rows]

    def get_approval_record(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                """SELECT approval_id,task_id,approved,approved_by,created_at
                   FROM ultron.approvals WHERE task_id=%s AND owner_id=%s""",
                (task_id, self.owner_id),
            ).fetchone()
            if row is None:
                return None
            return {**row, "approved": bool(row["approved"]),
                    "created_at": _timestamp(row["created_at"])}

    def list_pending_tasks(self, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as db:
            rows = db.execute(
                """SELECT task_id,owner_request_id,agent_id,capability,action,workspace_id,
                          status,created_at,updated_at FROM ultron.tasks
                   WHERE owner_id=%s AND status IN ('planned','awaiting_approval')
                   ORDER BY created_at LIMIT %s""",
                (self.owner_id, limit),
            ).fetchall()
            return [{**row, "created_at": _timestamp(row["created_at"]),
                     "updated_at": _timestamp(row["updated_at"])} for row in rows]

    def queue_snapshot(self, *, now_epoch: int | None = None) -> dict[str, Any]:
        import time
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        with self._connect() as db:
            rows = db.execute(
                """SELECT status,COUNT(*) AS total FROM ultron.tasks
                   WHERE owner_id=%s GROUP BY status""", (self.owner_id,)
            ).fetchall()
            counts = {row["status"]: row["total"] for row in rows}
            active = db.execute(
                "SELECT COUNT(*) AS total FROM ultron.task_leases WHERE owner_id=%s AND expires_at>%s",
                (self.owner_id, _epoch(now)),
            ).fetchone()["total"]
            expired = db.execute(
                "SELECT COUNT(*) AS total FROM ultron.task_leases WHERE owner_id=%s AND expires_at<=%s",
                (self.owner_id, _epoch(now)),
            ).fetchone()["total"]
            oldest = db.execute(
                """SELECT MIN(created_at) AS created_at FROM ultron.tasks
                   WHERE owner_id=%s AND status IN ('planned','awaiting_approval')""",
                (self.owner_id,),
            ).fetchone()["created_at"]
            return {"tasks_by_status": counts, "active_leases": active,
                    "expired_leases": expired,
                    "oldest_pending_age_seconds": max(0, now - int(oldest.timestamp()))
                    if oldest else None}

    def list_audit_events(self, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as db:
            rows = db.execute(
                """SELECT event_id,event_type,extract(epoch from created_at)::bigint AS timestamp,
                          metadata FROM ultron.audit_events
                   WHERE owner_id=%s ORDER BY event_id DESC LIMIT %s""",
                (self.owner_id, limit),
            ).fetchall()
            return [{**row, "metadata": dict(row["metadata"])} for row in rows]


def store_from_environment(owner_id: str | None = None, *, auth_subject: str | None = None):
    """Build the configured store; SQLite remains the safe default until cutover."""
    database_url = os.environ.get("ULTRON_DATABASE_URL")
    if not database_url:
        return None
    selected_owner_id = os.environ.get("ULTRON_OWNER_ID") or owner_id
    if not selected_owner_id:
        raise PostgresConfigurationError("A stable owner ID is required with ULTRON_DATABASE_URL")
    return PostgresStore(database_url, selected_owner_id, auth_subject=auth_subject)
