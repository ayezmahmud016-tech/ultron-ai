"""Owner-scoped encrypted conversation history for ULTRON."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from time import time
from typing import Any
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken


class ConversationStoreError(RuntimeError):
    """Conversation access failed without disclosing private content."""


class ConversationStore:
    """SQLite metadata plus Fernet-encrypted message bodies, scoped by owner ID."""

    def __init__(self, db_path: str | Path, encryption_key: str | bytes) -> None:
        key = encryption_key.encode("ascii") if isinstance(encryption_key, str) else encryption_key
        try:
            self._fernet = Fernet(key)
        except Exception as exc:
            raise ValueError("A valid Fernet conversation key is required") from exc
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._path.is_symlink():
            raise ValueError("Conversation database must not be a symbolic link")
        descriptor = os.open(self._path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        os.close(descriptor)
        os.chmod(self._path, 0o600)
        self._lock = RLock()
        self._initialize()

    def _connect(self):
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA secure_delete=ON")
        return conn

    @contextmanager
    def _connection(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _initialize(self) -> None:
        with self._lock, self._connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS conversations (
                    conversation_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_conversations_owner_updated
                    ON conversations(owner_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id TEXT NOT NULL UNIQUE,
                    conversation_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content_ciphertext BLOB NOT NULL,
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY(conversation_id) REFERENCES conversations(conversation_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_messages_conversation_sequence
                    ON conversation_messages(conversation_id, sequence DESC);
            """)

    @staticmethod
    def _validate_owner(owner_id: str) -> None:
        if not isinstance(owner_id, str) or not owner_id.strip() or len(owner_id) > 128:
            raise ValueError("A valid owner ID is required")

    def create_conversation(self, owner_id: str) -> dict[str, Any]:
        self._validate_owner(owner_id)
        now = int(time())
        conversation_id = str(uuid4())
        with self._lock, self._connection() as conn:
            conn.execute(
                "INSERT INTO conversations(conversation_id, owner_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (conversation_id, owner_id, now, now),
            )
        return {"conversation_id": conversation_id, "created_at": now, "updated_at": now}

    def append_message(self, owner_id: str, conversation_id: str,
                       role: str, content: str) -> dict[str, Any]:
        self._validate_owner(owner_id)
        if role not in ("user", "assistant"):
            raise ValueError("Only user and assistant messages may be stored")
        if not isinstance(content, str) or not content.strip() or len(content) > 50_000:
            raise ValueError("Message content must contain 1 to 50000 characters")
        ciphertext = self._fernet.encrypt(content.encode("utf-8"))
        now = int(time())
        message_id = str(uuid4())
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            owner = conn.execute(
                "SELECT owner_id FROM conversations WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()
            if owner is None or owner["owner_id"] != owner_id:
                raise ConversationStoreError("Conversation not found")
            conn.execute(
                "INSERT INTO conversation_messages"
                "(message_id, conversation_id, owner_id, role, content_ciphertext, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (message_id, conversation_id, owner_id, role, ciphertext, now),
            )
            conn.execute(
                "UPDATE conversations SET updated_at=? WHERE conversation_id=? AND owner_id=?",
                (now, conversation_id, owner_id),
            )
        return {"message_id": message_id, "role": role, "created_at": now}

    def list_conversations(self, owner_id: str, *, limit: int = 50) -> tuple[dict[str, Any], ...]:
        self._validate_owner(owner_id)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                """SELECT c.conversation_id, c.created_at, c.updated_at,
                          COUNT(m.sequence) AS message_count
                   FROM conversations c
                   LEFT JOIN conversation_messages m
                     ON m.conversation_id=c.conversation_id AND m.owner_id=c.owner_id
                   WHERE c.owner_id=?
                   GROUP BY c.conversation_id
                   ORDER BY c.updated_at DESC, c.conversation_id
                   LIMIT ?""",
                (owner_id, limit),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def get_messages(self, owner_id: str, conversation_id: str, *,
                     limit: int = 20) -> tuple[dict[str, Any], ...]:
        self._validate_owner(owner_id)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        with self._lock, self._connection() as conn:
            owner = conn.execute(
                "SELECT 1 FROM conversations WHERE conversation_id=? AND owner_id=?",
                (conversation_id, owner_id),
            ).fetchone()
            if owner is None:
                raise ConversationStoreError("Conversation not found")
            rows = conn.execute(
                """SELECT message_id, role, content_ciphertext, created_at
                   FROM conversation_messages
                   WHERE conversation_id=? AND owner_id=?
                   ORDER BY sequence DESC LIMIT ?""",
                (conversation_id, owner_id, limit),
            ).fetchall()
        messages = []
        try:
            for row in reversed(rows):
                content = self._fernet.decrypt(row["content_ciphertext"]).decode("utf-8")
                messages.append({
                    "message_id": row["message_id"], "role": row["role"],
                    "content": content, "created_at": row["created_at"],
                })
        except (InvalidToken, UnicodeDecodeError) as exc:
            raise ConversationStoreError("Conversation data could not be decrypted") from exc
        return tuple(messages)

    def delete_conversation(self, owner_id: str, conversation_id: str) -> bool:
        self._validate_owner(owner_id)
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "DELETE FROM conversations WHERE conversation_id=? AND owner_id=?",
                (conversation_id, owner_id),
            )
            deleted = cursor.rowcount == 1
        if deleted:
            # Best effort WAL truncation after secure_delete; encrypted backups need
            # their own retention/deletion policy.
            try:
                with self._connection() as conn:
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
        return deleted
