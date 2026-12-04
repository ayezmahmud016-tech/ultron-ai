"""Encrypted credential vault and default-deny agent permission broker."""
from __future__ import annotations
import re, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from cryptography.fernet import Fernet, InvalidToken

_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{1,127}$")
_PURPOSE = re.compile(r"^[a-z][a-z0-9_.:-]{1,63}$")


class VaultError(ValueError):
    pass


class CredentialVault:
    """Fernet-encrypted SQLite vault; key material must be managed out-of-band."""
    def __init__(self, database_path: str, encryption_key: str | bytes):
        key = encryption_key.encode() if isinstance(encryption_key, str) else encryption_key
        try:
            self._fernet = Fernet(key)
        except Exception as exc:
            raise ValueError("Vault encryption key must be a valid Fernet key") from exc
        self.database_path = database_path
        if database_path != ":memory:":
            Path(database_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.database_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _initialize(self):
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS credentials(
                credential_id TEXT PRIMARY KEY, name TEXT NOT NULL,
                ciphertext BLOB NOT NULL, created_at INTEGER NOT NULL,
                revoked_at INTEGER)""")
            db.execute("""CREATE TABLE IF NOT EXISTS vault_audit(
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL, timestamp INTEGER NOT NULL,
                credential_id TEXT, agent_id TEXT, purpose TEXT, grant_id TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS credential_grants(
                grant_id TEXT PRIMARY KEY,
                credential_id TEXT NOT NULL REFERENCES credentials(credential_id),
                agent_id TEXT NOT NULL, purpose TEXT NOT NULL,
                expires_at INTEGER, created_at INTEGER NOT NULL,
                revoked_at INTEGER,
                UNIQUE(credential_id, agent_id, purpose))""")

    @staticmethod
    def _validate(value: str, pattern: re.Pattern, label: str):
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise VaultError(f"Invalid {label}")

    def store(self, name: str, secret_value: str) -> dict:
        self._validate(name, _NAME, "credential name")
        if not isinstance(secret_value, str) or not secret_value or len(secret_value.encode()) > 65536:
            raise VaultError("Credential value must contain 1-65536 UTF-8 bytes")
        credential_id = secrets.token_urlsafe(18)
        ciphertext = self._fernet.encrypt(secret_value.encode("utf-8"))
        now = int(time.time())
        with self._db() as db:
            db.execute("INSERT INTO credentials VALUES(?,?,?,?,NULL)",
                       (credential_id, name, ciphertext, now))
            db.execute("INSERT INTO vault_audit(event_type,timestamp,credential_id) VALUES(?,?,?)",
                       ("credential_stored", now, credential_id))
        return {"credential_id": credential_id, "name": name, "created_at": now}

    def list_credentials(self) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT credential_id,name,created_at,revoked_at FROM credentials ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]

    def grant(self, credential_id: str, agent_id: str, purpose: str,
              expires_at: int | None = None) -> dict:
        self._validate(agent_id, _NAME, "agent ID")
        self._validate(purpose, _PURPOSE, "purpose")
        now = int(time.time())
        if expires_at is not None and (type(expires_at) is not int or expires_at <= now):
            raise VaultError("Grant expiry must be a future Unix timestamp")
        grant_id = secrets.token_urlsafe(18)
        with self._db() as db:
            row = db.execute("SELECT revoked_at FROM credentials WHERE credential_id=?", (credential_id,)).fetchone()
            if row is None or row["revoked_at"] is not None:
                raise VaultError("Credential not found or revoked")
            try:
                db.execute("INSERT INTO credential_grants VALUES(?,?,?,?,?,?,NULL)",
                           (grant_id, credential_id, agent_id, purpose, expires_at, now))
                db.execute("""INSERT INTO vault_audit(event_type,timestamp,credential_id,agent_id,purpose,grant_id)
                    VALUES(?,?,?,?,?,?)""", ("credential_granted", now, credential_id, agent_id, purpose, grant_id))
            except sqlite3.IntegrityError as exc:
                raise VaultError("Equivalent credential grant already exists") from exc
        return {"grant_id": grant_id, "credential_id": credential_id,
                "agent_id": agent_id, "purpose": purpose, "expires_at": expires_at}

    def list_grants(self) -> list[dict]:
        with self._db() as db:
            rows = db.execute("""SELECT grant_id,credential_id,agent_id,purpose,expires_at,
                created_at,revoked_at FROM credential_grants ORDER BY created_at""").fetchall()
        return [dict(row) for row in rows]

    def revoke_grant(self, grant_id: str) -> bool:
        with self._db() as db:
            cur = db.execute("UPDATE credential_grants SET revoked_at=? WHERE grant_id=? AND revoked_at IS NULL",
                             (int(time.time()), grant_id))
            if cur.rowcount:
                db.execute("INSERT INTO vault_audit(event_type,timestamp,grant_id) VALUES(?,?,?)",
                           ("credential_grant_revoked", int(time.time()), grant_id))
            return cur.rowcount == 1

    def revoke_credential(self, credential_id: str) -> bool:
        now = int(time.time())
        with self._db() as db:
            cur = db.execute("UPDATE credentials SET revoked_at=? WHERE credential_id=? AND revoked_at IS NULL",
                             (now, credential_id))
            if cur.rowcount:
                db.execute("UPDATE credential_grants SET revoked_at=? WHERE credential_id=? AND revoked_at IS NULL",
                           (now, credential_id))
                db.execute("INSERT INTO vault_audit(event_type,timestamp,credential_id) VALUES(?,?,?)",
                           ("credential_revoked", now, credential_id))
            return cur.rowcount == 1

    def list_audit_events(self, limit: int = 100) -> list[dict]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._db() as db:
            rows = db.execute("""SELECT event_id,event_type,timestamp,credential_id,
                agent_id,purpose,grant_id FROM vault_audit ORDER BY event_id DESC LIMIT ?""",
                (limit,)).fetchall()
        return [dict(row) for row in rows]

    def resolve_for_agent(self, credential_id: str, agent_id: str, purpose: str,
                          *, now_epoch: int | None = None) -> str:
        """Trusted-adapter-only secret retrieval; never expose through an HTTP read route."""
        self._validate(agent_id, _NAME, "agent ID")
        self._validate(purpose, _PURPOSE, "purpose")
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        with self._db() as db:
            row = db.execute("""SELECT c.ciphertext FROM credentials c
                JOIN credential_grants g ON g.credential_id=c.credential_id
                WHERE c.credential_id=? AND g.agent_id=? AND g.purpose=?
                AND c.revoked_at IS NULL AND g.revoked_at IS NULL
                AND (g.expires_at IS NULL OR g.expires_at>?) LIMIT 1""",
                (credential_id, agent_id, purpose, now)).fetchone()
        if row is None:
            with self._db() as db:
                db.execute("""INSERT INTO vault_audit(event_type,timestamp,credential_id,agent_id,purpose)
                    VALUES(?,?,?,?,?)""", ("credential_access_denied", now, credential_id, agent_id, purpose))
            raise PermissionError("No active grant for this agent, credential and purpose")
        with self._db() as db:
            db.execute("""INSERT INTO vault_audit(event_type,timestamp,credential_id,agent_id,purpose)
                VALUES(?,?,?,?,?)""", ("credential_access_allowed", now, credential_id, agent_id, purpose))
        try:
            return self._fernet.decrypt(row["ciphertext"]).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as exc:
            raise VaultError("Credential ciphertext authentication failed") from exc
