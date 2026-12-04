"""Owner authentication service: scrypt passwords, signed short-lived access tokens,
and rotating opaque refresh tokens. No credentials are logged or returned.
"""
from __future__ import annotations
import base64, hashlib, hmac, json, os, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class AuthenticationError(ValueError):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _password_hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=64)


class OwnerAuthService:
    def __init__(self, database_path: str, signing_secret: str | bytes,
                 *, access_ttl_seconds: int = 300, refresh_ttl_seconds: int = 86400 * 30):
        self.database_path = database_path
        self._secret = signing_secret.encode() if isinstance(signing_secret, str) else signing_secret
        if len(self._secret) < 32:
            raise ValueError("Auth signing secret must be at least 32 bytes")
        if not 60 <= access_ttl_seconds <= 900:
            raise ValueError("Access token TTL must be 60-900 seconds")
        if not 3600 <= refresh_ttl_seconds <= 86400 * 90:
            raise ValueError("Refresh token TTL must be 1 hour-90 days")
        self.access_ttl_seconds = access_ttl_seconds
        self.refresh_ttl_seconds = refresh_ttl_seconds
        if database_path != ":memory:":
            Path(database_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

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

    def _init_db(self):
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS owners(
                owner_id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE,
                salt BLOB NOT NULL, password_hash BLOB NOT NULL,
                created_at INTEGER NOT NULL, disabled INTEGER NOT NULL DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS refresh_sessions(
                token_hash TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES owners(owner_id),
                expires_at INTEGER NOT NULL, created_at INTEGER NOT NULL,
                revoked_at INTEGER)""")
            db.execute("CREATE INDEX IF NOT EXISTS idx_refresh_owner ON refresh_sessions(owner_id)")

    def bootstrap_owner(self, username: str, password: str) -> None:
        username = username.strip().lower()
        if not 3 <= len(username) <= 64 or any(ch.isspace() for ch in username):
            raise ValueError("Username must be 3-64 characters without spaces")
        if len(password) < 12 or len(password) > 1024:
            raise ValueError("Initial password must be 12-1024 characters")
        salt = secrets.token_bytes(16)
        digest = _password_hash(password, salt)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("SELECT COUNT(*) FROM owners").fetchone()[0]
            if count:
                raise RuntimeError("An owner account already exists; bootstrap is disabled")
            db.execute("INSERT INTO owners(owner_id,username,salt,password_hash,created_at) VALUES(?,?,?,?,?)",
                       (secrets.token_urlsafe(18), username, salt, digest, int(time.time())))

    def get_single_owner_id(self) -> str:
        """Return the configured single owner's stable ID for persistence partitioning."""
        with self._db() as db:
            rows = db.execute("SELECT owner_id FROM owners WHERE disabled=0 ORDER BY created_at").fetchall()
        if len(rows) != 1:
            raise RuntimeError("ULTRON currently requires exactly one active owner account")
        return rows[0]["owner_id"]

    def _issue_access(self, owner_id: str, username: str, now: int) -> str:
        payload = {"sub": owner_id, "usr": username, "iat": now,
                   "exp": now + self.access_ttl_seconds, "typ": "access"}
        body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
        sig = hmac.new(self._secret, body.encode(), hashlib.sha256).digest()
        return body + "." + _b64(sig)

    def verify_access(self, token: str, *, now_epoch: int | None = None) -> dict[str, Any]:
        if not isinstance(token, str) or len(token) > 4096 or token.count(".") != 1:
            raise AuthenticationError("Invalid access token")
        body, signature = token.split(".", 1)
        try:
            expected = hmac.new(self._secret, body.encode(), hashlib.sha256).digest()
            if not hmac.compare_digest(expected, _unb64(signature)):
                raise AuthenticationError("Invalid access token")
            claims = json.loads(_unb64(body))
        except AuthenticationError:
            raise
        except Exception as exc:
            raise AuthenticationError("Invalid access token") from exc
        now = int(time.time()) if now_epoch is None else int(now_epoch)
        if claims.get("typ") != "access" or not claims.get("sub") or type(claims.get("exp")) is not int or claims["exp"] <= now:
            raise AuthenticationError("Access token expired or invalid")
        with self._db() as db:
            owner = db.execute("SELECT username,disabled FROM owners WHERE owner_id=?", (claims["sub"],)).fetchone()
        if owner is None or owner["disabled"] or owner["username"] != claims.get("usr"):
            raise AuthenticationError("Owner account unavailable")
        return {"owner_id": claims["sub"], "username": owner["username"]}

    def login(self, username: str, password: str) -> dict[str, Any]:
        with self._db() as db:
            owner = db.execute("SELECT * FROM owners WHERE username=?", (username.strip().lower(),)).fetchone()
        if owner is None or owner["disabled"]:
            raise AuthenticationError("Invalid username or password")
        candidate = _password_hash(password, owner["salt"])
        if not hmac.compare_digest(candidate, owner["password_hash"]):
            raise AuthenticationError("Invalid username or password")
        now = int(time.time())
        refresh = secrets.token_urlsafe(48)
        token_hash = hashlib.sha256(refresh.encode()).hexdigest()
        with self._db() as db:
            db.execute("INSERT INTO refresh_sessions VALUES(?,?,?,?,NULL)",
                       (token_hash, owner["owner_id"], now + self.refresh_ttl_seconds, now))
        return {"access_token": self._issue_access(owner["owner_id"], owner["username"], now),
                "refresh_token": refresh, "token_type": "Bearer",
                "expires_in": self.access_ttl_seconds}

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        if not isinstance(refresh_token, str) or len(refresh_token) > 512:
            raise AuthenticationError("Invalid refresh token")
        digest = hashlib.sha256(refresh_token.encode()).hexdigest()
        now = int(time.time())
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT s.*,o.username,o.disabled FROM refresh_sessions s
                JOIN owners o ON o.owner_id=s.owner_id WHERE token_hash=?""", (digest,)).fetchone()
            if row is None or row["revoked_at"] is not None or row["expires_at"] <= now or row["disabled"]:
                raise AuthenticationError("Refresh token expired or revoked")
            db.execute("UPDATE refresh_sessions SET revoked_at=? WHERE token_hash=?", (now, digest))
            new_refresh = secrets.token_urlsafe(48)
            new_hash = hashlib.sha256(new_refresh.encode()).hexdigest()
            db.execute("INSERT INTO refresh_sessions VALUES(?,?,?,?,NULL)",
                       (new_hash, row["owner_id"], now + self.refresh_ttl_seconds, now))
        return {"access_token": self._issue_access(row["owner_id"], row["username"], now),
                "refresh_token": new_refresh, "token_type": "Bearer",
                "expires_in": self.access_ttl_seconds}

    def logout(self, refresh_token: str) -> None:
        digest = hashlib.sha256(refresh_token.encode()).hexdigest()
        with self._db() as db:
            db.execute("UPDATE refresh_sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",
                       (int(time.time()), digest))
