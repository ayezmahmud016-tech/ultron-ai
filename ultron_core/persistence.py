"""SQLite persistence for ULTRON task, approval, grant, result, and audit metadata.

Adapters and credentials are never persisted. Callers must not put secrets or
unnecessary personal data in task payloads/results.
"""
from __future__ import annotations
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping

SCHEMA_VERSION = 3

class SQLiteStore:
    """SQLite metadata store; database file must be access-controlled by deployment."""
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            Path(self.database_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.database_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 10000")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _initialize(self) -> None:
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS schema_meta (version INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS agents (
                    agent_id TEXT PRIMARY KEY, display_name TEXT NOT NULL,
                    workspace_id TEXT NOT NULL UNIQUE, capabilities_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY, owner_request_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL REFERENCES agents(agent_id), capability TEXT NOT NULL,
                    action TEXT NOT NULL, input_json TEXT NOT NULL, workspace_id TEXT NOT NULL,
                    status TEXT NOT NULL, approval_id TEXT, created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_status_created ON tasks(status, created_at);
                CREATE INDEX IF NOT EXISTS idx_tasks_owner_request ON tasks(owner_request_id);
                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE REFERENCES tasks(task_id),
                    approved INTEGER NOT NULL CHECK(approved IN (0,1)), approved_by TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workspace_grants (
                    grant_id TEXT PRIMARY KEY, source_agent_id TEXT NOT NULL REFERENCES agents(agent_id),
                    target_workspace_id TEXT NOT NULL, operations_json TEXT NOT NULL,
                    expires_at_epoch INTEGER, created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_results (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
                    agent_id TEXT NOT NULL REFERENCES agents(agent_id),
                    success INTEGER NOT NULL CHECK(success IN (0,1)),
                    output_json TEXT NOT NULL, error TEXT, created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL,
                    timestamp INTEGER NOT NULL, metadata_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_events(timestamp);
                CREATE TABLE IF NOT EXISTS approval_nonces (
                    nonce TEXT PRIMARY KEY, task_id TEXT NOT NULL,
                    consumed_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_leases (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
                    worker_id TEXT NOT NULL, acquired_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL
                );
            """)
            row = db.execute("SELECT version FROM schema_meta LIMIT 1").fetchone()
            if row is None:
                db.execute("INSERT INTO schema_meta(version) VALUES (?)", (SCHEMA_VERSION,))
            elif row["version"] in (1, 2):
                db.execute("UPDATE schema_meta SET version = ?", (SCHEMA_VERSION,))
            elif row["version"] != SCHEMA_VERSION:
                raise RuntimeError(f"Unsupported database schema {row['version']}; expected {SCHEMA_VERSION}")

    def register_agent(self, *, agent_id: str, display_name: str, workspace_id: str,
                       capabilities: set[str] | frozenset[str], enabled: bool,
                       created_at: int) -> None:
        with self._connect() as db:
            db.execute("""INSERT INTO agents VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                display_name=excluded.display_name,
                workspace_id=excluded.workspace_id,
                capabilities_json=excluded.capabilities_json,
                enabled=excluded.enabled""",
                (agent_id, display_name, workspace_id, json.dumps(sorted(capabilities)),
                 int(enabled), created_at))

    def save_task(self, task: Any, *, created_at: int, updated_at: int) -> None:
        with self._connect() as db:
            db.execute("""INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET status=excluded.status,
                approval_id=excluded.approval_id, updated_at=excluded.updated_at""",
                (task.task_id, task.owner_request_id, task.agent_id, task.capability,
                 task.action.value, json.dumps(dict(task.input_data)), task.workspace_id,
                 task.status.value, task.approval_id, created_at, updated_at))

    def save_approval(self, approval: Any, *, created_at: int) -> None:
        with self._connect() as db:
            db.execute("""INSERT INTO approvals VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET approval_id=excluded.approval_id,
                approved=excluded.approved, approved_by=excluded.approved_by""",
                (approval.approval_id, approval.task_id, int(approval.approved),
                 approval.approved_by, created_at))

    def save_grant(self, grant: Any, *, created_at: int) -> None:
        with self._connect() as db:
            db.execute("INSERT INTO workspace_grants VALUES (?, ?, ?, ?, ?, ?)",
                (grant.grant_id, grant.source_agent_id, grant.target_workspace_id,
                 json.dumps(sorted(grant.operations)), grant.expires_at_epoch, created_at))

    def save_result(self, result: Any, *, created_at: int) -> None:
        with self._connect() as db:
            db.execute("""INSERT INTO task_results VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET success=excluded.success,
                output_json=excluded.output_json, error=excluded.error""",
                (result.task_id, result.agent_id, int(result.success),
                 json.dumps(dict(result.output)), result.error, created_at))

    def append_audit(self, event_type: str, timestamp: int, metadata: Mapping[str, Any]) -> None:
        forbidden = {"password", "secret", "token", "authorization", "api_key", "otp"}
        if forbidden.intersection(str(key).lower() for key in metadata):
            raise ValueError("Audit metadata contains a prohibited secret-like field")
        with self._connect() as db:
            db.execute("INSERT INTO audit_events(event_type, timestamp, metadata_json) VALUES (?, ?, ?)",
                       (event_type, timestamp, json.dumps(dict(metadata))))



    def claim_task(self, task_id: str, worker_id: str, *, lease_seconds: int = 60,
                   now_epoch: int | None = None) -> bool:
        """Atomically claim an approved/planned task; only one worker can win."""
        import time
        if not worker_id or not 1 <= lease_seconds <= 900:
            raise ValueError("worker_id and a lease between 1 and 900 seconds are required")
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                """UPDATE tasks SET status='running', updated_at=?
                   WHERE task_id=? AND (
                     status='planned' OR (
                       status='awaiting_approval' AND EXISTS (
                         SELECT 1 FROM approvals
                         WHERE approvals.task_id=tasks.task_id AND approvals.approved=1
                       )
                     )
                   )""", (now, task_id)
            )
            if cursor.rowcount != 1:
                return False
            db.execute(
                """INSERT INTO task_leases(task_id, worker_id, acquired_at, expires_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(task_id) DO UPDATE SET worker_id=excluded.worker_id,
                   acquired_at=excluded.acquired_at, expires_at=excluded.expires_at""",
                (task_id, worker_id, now, now + lease_seconds),
            )
            return True

    def release_task_lease(self, task_id: str, worker_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM task_leases WHERE task_id=? AND worker_id=?",
                (task_id, worker_id),
            )
            return cursor.rowcount == 1

    def list_expired_task_leases(self, *, now_epoch: int | None = None) -> list[dict[str, Any]]:
        import time
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        with self._connect() as db:
            rows = db.execute(
                """SELECT task_id, worker_id, acquired_at, expires_at
                   FROM task_leases WHERE expires_at <= ? ORDER BY expires_at""",
                (now,),
            ).fetchall()
            return [dict(row) for row in rows]

    def consume_approval_nonce(self, nonce: str, task_id: str, consumed_at: int) -> bool:
        """Atomically mark a signed approval token nonce as used exactly once."""
        try:
            with self._connect() as db:
                db.execute(
                    "INSERT INTO approval_nonces(nonce, task_id, consumed_at) VALUES (?, ?, ?)",
                    (nonce, task_id, consumed_at),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def get_task_record(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["input"] = json.loads(item.pop("input_json"))
            return item


    def list_pending_task_records(self, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM tasks WHERE status IN ('planned','awaiting_approval')
                   ORDER BY created_at LIMIT ?""", (limit,)
            ).fetchall()
            records = []
            for row in rows:
                item = dict(row)
                item["input"] = json.loads(item.pop("input_json"))
                records.append(item)
            return records

    def revoke_workspace_grant(self, grant_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute("DELETE FROM workspace_grants WHERE grant_id=?", (grant_id,))
            return cursor.rowcount == 1

    def list_workspace_grants(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM workspace_grants ORDER BY created_at"
            ).fetchall()
            records = []
            for row in rows:
                item = dict(row)
                item["operations"] = json.loads(item.pop("operations_json"))
                records.append(item)
            return records

    def get_approval_record(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM approvals WHERE task_id=?", (task_id,)
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["approved"] = bool(item["approved"])
            return item

    def list_pending_tasks(self, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as db:
            rows = db.execute("""SELECT task_id, owner_request_id, agent_id, capability,
                action, workspace_id, status, created_at, updated_at FROM tasks
                WHERE status IN ('planned','awaiting_approval') ORDER BY created_at LIMIT ?""",
                (limit,)).fetchall()
            return [dict(row) for row in rows]

    def queue_snapshot(self, *, now_epoch: int | None = None) -> dict[str, Any]:
        """Return non-sensitive task queue and lease health counters."""
        import time
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        with self._connect() as db:
            rows = db.execute(
                "SELECT status, COUNT(*) AS total FROM tasks GROUP BY status"
            ).fetchall()
            counts = {row["status"]: row["total"] for row in rows}
            active = db.execute(
                "SELECT COUNT(*) AS total FROM task_leases WHERE expires_at > ?",
                (now,),
            ).fetchone()["total"]
            expired = db.execute(
                "SELECT COUNT(*) AS total FROM task_leases WHERE expires_at <= ?",
                (now,),
            ).fetchone()["total"]
            oldest = db.execute(
                "SELECT MIN(created_at) AS created_at FROM tasks "
                "WHERE status IN ('planned','awaiting_approval')"
            ).fetchone()["created_at"]
            return {
                "tasks_by_status": counts,
                "active_leases": active,
                "expired_leases": expired,
                "oldest_pending_age_seconds": (
                    max(0, now - oldest) if oldest is not None else None
                ),
            }

    def list_audit_events(self, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as db:
            rows = db.execute("""SELECT event_id,event_type,timestamp,metadata_json
                FROM audit_events ORDER BY event_id DESC LIMIT ?""", (limit,)).fetchall()
            events = []
            for row in rows:
                item = dict(row)
                item["metadata"] = json.loads(item.pop("metadata_json"))
                events.append(item)
            return events
