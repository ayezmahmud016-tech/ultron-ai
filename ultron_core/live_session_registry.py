"""Owner-scoped lifecycle registry for GPT-Live sessions."""
from __future__ import annotations
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from time import time


class LiveSessionRegistryError(RuntimeError):
    """Live session ownership or persistence check failed."""


class LiveSessionRegistry:
    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._path.is_symlink():
            raise ValueError("Live session database must not be a symbolic link")
        fd = os.open(self._path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        os.close(fd)
        os.chmod(self._path, 0o600)
        self._lock = RLock()
        with self._lock, self._connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS live_sessions (
                    session_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    ended_at INTEGER,
                    status TEXT NOT NULL CHECK(status IN ('active', 'ended'))
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_live_owner_status ON live_sessions(owner_id, status)")

    @contextmanager
    def _connection(self):
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA secure_delete=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _validate(owner_id: str, session_id: str) -> None:
        if not isinstance(owner_id, str) or not owner_id.strip() or len(owner_id) > 128:
            raise ValueError("A valid owner ID is required")
        if not isinstance(session_id, str) or not session_id.strip() or len(session_id) > 128:
            raise ValueError("A valid session ID is required")

    def register(self, owner_id: str, session_id: str) -> dict:
        self._validate(owner_id, session_id)
        now = int(time())
        with self._lock, self._connection() as conn:
            try:
                conn.execute(
                    "INSERT INTO live_sessions(session_id, owner_id, created_at, status) VALUES (?, ?, ?, 'active')",
                    (session_id, owner_id, now),
                )
            except sqlite3.IntegrityError as exc:
                raise LiveSessionRegistryError("Live session could not be registered") from exc
        return {"session_id": session_id, "created_at": now, "status": "active"}

    def is_active_owner(self, owner_id: str, session_id: str) -> bool:
        self._validate(owner_id, session_id)
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM live_sessions WHERE session_id=? AND owner_id=? AND status='active'",
                (session_id, owner_id),
            ).fetchone()
        return row is not None

    def mark_ended(self, owner_id: str, session_id: str) -> bool:
        self._validate(owner_id, session_id)
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                "UPDATE live_sessions SET status='ended', ended_at=? "
                "WHERE session_id=? AND owner_id=? AND status='active'",
                (int(time()), session_id, owner_id),
            )
        return cursor.rowcount == 1

    def list_active(self, owner_id: str) -> tuple[dict, ...]:
        if not isinstance(owner_id, str) or not owner_id.strip() or len(owner_id) > 128:
            raise ValueError("A valid owner ID is required")
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT session_id, created_at, status FROM live_sessions "
                "WHERE owner_id=? AND status='active' ORDER BY created_at DESC",
                (owner_id,),
            ).fetchall()
        return tuple(dict(row) for row in rows)
