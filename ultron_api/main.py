"""FastAPI entry point for ULTRON owner-authenticated API."""
from __future__ import annotations
import os
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from ultron_core.auth import AuthenticationError, OwnerAuthService

app = FastAPI(title="ULTRON API", version="0.1.0", docs_url="/docs", redoc_url=None)
_auth: OwnerAuthService | None = None
_bearer = HTTPBearer(auto_error=False)


def auth_service() -> OwnerAuthService:
    global _auth
    if _auth is None:
        db_path = os.environ.get("ULTRON_AUTH_DB", "data/ultron-auth.sqlite3")
        secret = os.environ.get("ULTRON_AUTH_SIGNING_SECRET")
        if not secret or len(secret.encode()) < 32:
            raise HTTPException(status_code=503, detail="ULTRON authentication is not configured")
        _auth = OwnerAuthService(db_path, secret)
        username = os.environ.get("ULTRON_BOOTSTRAP_USERNAME")
        password = os.environ.get("ULTRON_BOOTSTRAP_PASSWORD")
        if username and password:
            try:
                _auth.bootstrap_owner(username, password)
            except RuntimeError:
                pass  # Existing account: bootstrap remains closed.
    return _auth


class LoginBody(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class RefreshBody(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=512)


def current_owner(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Bearer access token required")
    try:
        return auth_service().verify_access(credentials.credentials)
    except AuthenticationError:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")


@app.get("/health")
def health():
    return {"service": "ultron-api", "status": "ok"}


@app.post("/v1/auth/login")
def login(body: LoginBody):
    try:
        return auth_service().login(body.username, body.password)
    except AuthenticationError:
        raise HTTPException(status_code=401, detail="Invalid username or password")


@app.post("/v1/auth/refresh")
def refresh(body: RefreshBody):
    try:
        return auth_service().refresh(body.refresh_token)
    except AuthenticationError:
        raise HTTPException(status_code=401, detail="Refresh token expired or revoked")


@app.post("/v1/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: RefreshBody, owner: dict = Depends(current_owner)):
    auth_service().logout(body.refresh_token)
    return None


@app.get("/v1/owner/me")
def owner_me(owner: dict = Depends(current_owner)):
    return {"owner_id": owner["owner_id"], "username": owner["username"],
            "role": "owner"}
