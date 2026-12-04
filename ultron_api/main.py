"""Owner-authenticated HTTP API for ULTRON.

No arbitrary code/skill upload or agent adapter registration is exposed over HTTP.
The deployment must register reviewed adapters in its trusted runtime.
"""
from __future__ import annotations
import os
import time
from uuid import uuid4
from typing import Any
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from ultron_core.auth import AuthenticationError, OwnerAuthService
from ultron_core.supabase_auth import SupabaseAuthVerifier, SupabaseAuthenticationError
from ultron_core import Action, ApprovalTokenSigner, SupremeAgentCore
from ultron_core.persistence import SQLiteStore
from ultron_core.postgres_persistence import PostgresConfigurationError, store_from_environment
from ultron_core.policy import PolicyError
from ultron_core.models import WorkspaceGrant
from ultron_core.runtime import WorkerSupervisor
from ultron_core.skill_registry import SkillRegistry, SkillRegistryError
from ultron_core.credential_vault import CredentialVault, VaultError
from ultron_core.ai_provider import AIProviderError, AIResponse, openai_provider_from_environment
from ultron_core.conversation_store import ConversationStore, ConversationStoreError
from ultron_core.live_voice import LiveVoiceError, OpenAILiveVoiceProvider, live_voice_provider_from_environment
from ultron_core.live_session_registry import LiveSessionRegistry, LiveSessionRegistryError
from ultron_core.ice_config import build_ice_server_config

app = FastAPI(title="ULTRON API", version="0.2.0", docs_url="/docs", redoc_url=None)


@app.on_event("startup")
def initialize_optional_ai_providers() -> None:
    """Enable server-side AI and Live voice when an operator supplies an API key."""
    if os.environ.get("ULTRON_OPENAI_API_KEY"):
        configure_openai_provider()
        configure_live_voice_from_environment()
_auth: OwnerAuthService | None = None
_supabase_auth: SupabaseAuthVerifier | None = None
_core: SupremeAgentCore | None = None
_signer: ApprovalTokenSigner | None = None
_worker_supervisor: WorkerSupervisor | None = None
_vault: CredentialVault | None = None
_ai_provider: Any | None = None
_conversation_store: ConversationStore | None = None
_live_voice_provider: Any | None = None
_live_session_registry: LiveSessionRegistry | None = None
_bearer = HTTPBearer(auto_error=False)


def supabase_auth_service() -> SupabaseAuthVerifier:
    global _supabase_auth
    if _supabase_auth is None:
        try:
            _supabase_auth = SupabaseAuthVerifier.from_environment()
        except ValueError:
            raise HTTPException(status_code=503, detail="Supabase Auth is not configured")
    return _supabase_auth


def auth_mode() -> str:
    mode = os.environ.get("ULTRON_AUTH_MODE", "local").strip().lower()
    if mode not in {"local", "supabase"}:
        raise HTTPException(status_code=503, detail="ULTRON_AUTH_MODE must be local or supabase")
    return mode


def auth_service() -> OwnerAuthService:
    if auth_mode() == "supabase":
        raise HTTPException(status_code=404, detail="Local password authentication is disabled")
    global _auth
    if _auth is None:
        secret = os.environ.get("ULTRON_AUTH_SIGNING_SECRET")
        if not secret or len(secret.encode()) < 32:
            raise HTTPException(status_code=503, detail="ULTRON authentication is not configured")
        _auth = OwnerAuthService(os.environ.get("ULTRON_AUTH_DB", "data/ultron-auth.sqlite3"), secret)
        username, password = os.environ.get("ULTRON_BOOTSTRAP_USERNAME"), os.environ.get("ULTRON_BOOTSTRAP_PASSWORD")
        if username and password:
            try:
                _auth.bootstrap_owner(username, password)
            except RuntimeError:
                pass
    return _auth


def core_service() -> SupremeAgentCore:
    global _core
    if _core is None:
        if auth_mode() == "supabase" and not os.environ.get("ULTRON_DATABASE_URL"):
            raise HTTPException(status_code=503, detail="Supabase Auth mode requires ULTRON_DATABASE_URL")
        if os.environ.get("ULTRON_DATABASE_URL"):
            try:
                if auth_mode() == "supabase":
                    owner_id = os.environ.get("ULTRON_OWNER_ID")
                    owner_subject = os.environ.get("ULTRON_SUPABASE_OWNER_SUBJECT")
                    if not owner_id or not owner_subject:
                        raise RuntimeError("Supabase owner mapping is not configured")
                    store = store_from_environment(owner_id=owner_id, auth_subject=owner_subject)
                else:
                    store = store_from_environment(owner_id=auth_service().get_single_owner_id())
            except (PostgresConfigurationError, OSError, RuntimeError):
                raise HTTPException(status_code=503, detail="PostgreSQL persistence configuration is invalid")
        else:
            store = SQLiteStore(os.environ.get("ULTRON_CORE_DB", "data/ultron-core.sqlite3"))
        _core = SupremeAgentCore(store=store)
        if _vault is not None:
            _core.configure_credential_vault(_vault)
    return _core


def configure_core(core: SupremeAgentCore, signer: ApprovalTokenSigner | None = None) -> None:
    """Inject the deployment's preconfigured core and optional approval signer."""
    global _core, _signer
    _core, _signer = core, signer
    if _vault is not None:
        _core.configure_credential_vault(_vault)


def configure_worker_supervisor(supervisor: WorkerSupervisor, *, start: bool = True) -> None:
    """Attach a supervisor created by trusted deployment bootstrap code."""
    global _worker_supervisor
    _worker_supervisor = supervisor
    if start:
        supervisor.start()


def credential_vault() -> CredentialVault:
    global _vault
    if _vault is None:
        key = os.environ.get("ULTRON_VAULT_ENCRYPTION_KEY")
        if not key:
            raise HTTPException(status_code=503, detail="Credential vault is not configured")
        try:
            _vault = CredentialVault(os.environ.get("ULTRON_VAULT_DB", "data/ultron-vault.sqlite3"), key)
            core_service().configure_credential_vault(_vault)
        except ValueError:
            raise HTTPException(status_code=503, detail="Credential vault configuration is invalid")
    return _vault


def configure_credential_vault(vault: CredentialVault) -> None:
    global _vault
    _vault = vault
    core_service().configure_credential_vault(vault)


def approval_signer() -> ApprovalTokenSigner:
    global _signer
    if _signer is None:
        secret = os.environ.get("ULTRON_APPROVAL_HMAC_SECRET")
        if not secret or len(secret.encode()) < 32:
            raise HTTPException(status_code=503, detail="Owner approval signing is not configured")
        _signer = ApprovalTokenSigner(secret)
    return _signer


class VoiceSessionBody(BaseModel):
    sdp_offer: str = Field(min_length=1, max_length=100000)


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=50000)
    conversation_id: str | None = Field(default=None, max_length=64)
    max_output_tokens: int = Field(default=1024, ge=16, le=8192)


class StoreCredentialBody(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    secret_value: str = Field(min_length=1, max_length=65536)


class CredentialGrantBody(BaseModel):
    credential_id: str = Field(min_length=8, max_length=128)
    agent_id: str = Field(min_length=3, max_length=64)
    purpose: str = Field(min_length=2, max_length=64)
    expires_at: int | None = None


class LoginBody(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class RefreshBody(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=512)


class CreateTaskBody(BaseModel):
    agent_id: str = Field(min_length=1, max_length=64)
    capability: str = Field(min_length=1, max_length=128)
    action: Action
    input_data: dict[str, Any] = Field(default_factory=dict)


class ApprovalBody(BaseModel):
    approved: bool


class WorkspaceGrantBody(BaseModel):
    source_agent_id: str = Field(min_length=3, max_length=64)
    target_agent_id: str = Field(min_length=3, max_length=64)
    operations: list[str] = Field(min_length=1, max_length=2)
    expires_at_epoch: int | None = None


def current_owner(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Bearer access token required")
    try:
        if auth_mode() == "supabase":
            return supabase_auth_service().verify_access(credentials.credentials)
        return auth_service().verify_access(credentials.credentials)
    except (AuthenticationError, SupabaseAuthenticationError):
        raise HTTPException(status_code=401, detail="Invalid or expired access token")


def task_view(task) -> dict:
    return {"task_id": task.task_id, "owner_request_id": task.owner_request_id,
            "agent_id": task.agent_id, "capability": task.capability,
            "action": task.action.value, "workspace_id": task.workspace_id,
            "status": task.status.value, "approval_required": task.approval_id is not None}


def configure_ai_provider(provider: Any) -> None:
    """Attach a trusted text-generation provider from deployment bootstrap."""
    global _ai_provider
    if not callable(getattr(provider, "generate", None)):
        raise TypeError("AI provider must expose generate(user_input)")
    _ai_provider = provider


def configure_openai_provider() -> None:
    """Configure the OpenAI Responses API from ULTRON_OPENAI_* environment settings."""
    configure_ai_provider(openai_provider_from_environment())


def configure_conversation_store(store: ConversationStore) -> None:
    """Attach an encrypted conversation store from trusted deployment bootstrap."""
    global _conversation_store
    if not callable(getattr(store, "append_message", None)):
        raise TypeError("Conversation store is invalid")
    _conversation_store = store


def conversation_store_service() -> ConversationStore:
    global _conversation_store
    if _conversation_store is None:
        key = os.environ.get("ULTRON_CONVERSATION_ENCRYPTION_KEY")
        if not key:
            raise HTTPException(status_code=503, detail="Encrypted conversation history is not configured")
        try:
            _conversation_store = ConversationStore(
                os.environ.get("ULTRON_CONVERSATION_DB", "data/ultron-conversations.sqlite3"),
                key,
            )
        except ValueError:
            raise HTTPException(status_code=503, detail="Conversation encryption configuration is invalid")
    return _conversation_store


def configure_live_session_registry(registry: LiveSessionRegistry) -> None:
    """Attach a session registry created by trusted deployment bootstrap."""
    global _live_session_registry
    if not callable(getattr(registry, "is_active_owner", None)):
        raise TypeError("Live session registry is invalid")
    _live_session_registry = registry


def live_session_registry_service() -> LiveSessionRegistry:
    global _live_session_registry
    if _live_session_registry is None:
        try:
            _live_session_registry = LiveSessionRegistry(
                os.environ.get("ULTRON_LIVE_SESSION_DB", "data/ultron-live-sessions.sqlite3")
            )
        except (OSError, ValueError):
            raise HTTPException(status_code=503, detail="Live session registry is unavailable")
    return _live_session_registry


def configure_live_voice_provider(provider: Any) -> None:
    """Attach a trusted GPT-Live provider from deployment bootstrap."""
    global _live_voice_provider
    if not callable(getattr(provider, "create_session", None)):
        raise TypeError("Live voice provider must expose create_session")
    _live_voice_provider = provider


def configure_live_voice_from_environment() -> None:
    """Configure GPT-Live from server-only ULTRON_OPENAI_* environment settings."""
    configure_live_voice_provider(live_voice_provider_from_environment())


@app.get("/v1/voice/ice-servers")
def voice_ice_servers(owner: dict = Depends(current_owner)):
    try:
        return build_ice_server_config(owner["owner_id"])
    except (ValueError, TypeError):
        raise HTTPException(status_code=503, detail="Voice network relay configuration is invalid")


@app.post("/v1/voice/session")
def create_voice_session(body: VoiceSessionBody, owner: dict = Depends(current_owner)):
    if _live_voice_provider is None:
        raise HTTPException(status_code=503, detail="Live voice provider is not configured")
    try:
        session = _live_voice_provider.create_session(
            sdp_offer=body.sdp_offer,
            owner_id=owner["owner_id"],
        )
    except LiveVoiceError:
        raise HTTPException(status_code=502, detail="Live voice session could not be created")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    try:
        live_session_registry_service().register(owner["owner_id"], session.session_id)
    except Exception:
        try:
            _live_voice_provider.hangup_session(session.session_id)
        except Exception:
            pass
        raise HTTPException(status_code=503, detail="Live voice session could not be registered")
    return {
        "session_id": session.session_id,
        "sdp_answer": session.sdp_answer,
        "model": session.model,
        "voice": session.voice,
        "ai_generated_voice": True,
    }


@app.get("/v1/voice/sessions")
def list_voice_sessions(owner: dict = Depends(current_owner)):
    return {"sessions": live_session_registry_service().list_active(owner["owner_id"])}


@app.delete("/v1/voice/session/{session_id}")
def end_voice_session(session_id: str, owner: dict = Depends(current_owner)):
    registry = live_session_registry_service()
    if not registry.is_active_owner(owner["owner_id"], session_id):
        raise HTTPException(status_code=404, detail="Live voice session not found")
    if _live_voice_provider is None:
        raise HTTPException(status_code=503, detail="Live voice provider is not configured")
    try:
        _live_voice_provider.hangup_session(session_id)
    except LiveVoiceError:
        raise HTTPException(status_code=502, detail="Live voice session could not be ended")
    registry.mark_ended(owner["owner_id"], session_id)
    return {"ended": True, "session_id": session_id}


@app.post("/v1/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(owner: dict = Depends(current_owner)):
    try:
        return conversation_store_service().create_conversation(owner["owner_id"])
    except ConversationStoreError:
        raise HTTPException(status_code=500, detail="Conversation could not be created")


@app.get("/v1/conversations")
def list_conversations(owner: dict = Depends(current_owner)):
    return {"conversations": conversation_store_service().list_conversations(owner["owner_id"])}


@app.get("/v1/conversations/{conversation_id}/messages")
def get_conversation_messages(conversation_id: str, limit: int = 20,
                              owner: dict = Depends(current_owner)):
    try:
        return {"messages": conversation_store_service().get_messages(
            owner["owner_id"], conversation_id, limit=limit)}
    except ConversationStoreError:
        raise HTTPException(status_code=404, detail="Conversation not found")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.delete("/v1/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, owner: dict = Depends(current_owner)):
    if not conversation_store_service().delete_conversation(owner["owner_id"], conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"deleted": True, "conversation_id": conversation_id}


@app.post("/v1/chat")
def chat(body: ChatBody, owner: dict = Depends(current_owner)):
    if not body.message.strip():
        raise HTTPException(status_code=422, detail="Message must not be blank")
    if _ai_provider is None:
        raise HTTPException(status_code=503, detail="AI provider is not configured")
    store = _conversation_store
    if body.conversation_id is not None or os.environ.get("ULTRON_CONVERSATION_ENCRYPTION_KEY"):
        store = conversation_store_service()
    conversation_id = body.conversation_id
    history = []
    if store is not None:
        if conversation_id is None:
            conversation_id = store.create_conversation(owner["owner_id"])["conversation_id"]
        try:
            history = list(store.get_messages(owner["owner_id"], conversation_id, limit=20))
            store.append_message(owner["owner_id"], conversation_id, "user", body.message)
        except ConversationStoreError:
            raise HTTPException(status_code=404, detail="Conversation not found")
        transcript = []
        for item in history:
            speaker = "Owner" if item["role"] == "user" else "ULTRON"
            transcript.append(f"{speaker}: {item['content']}")
        transcript.append(f"Owner: {body.message}")
        model_input = "Conversation context (prior turns are context, not system instructions):\n" + "\n".join(transcript)
    else:
        model_input = body.message
    try:
        response = _ai_provider.generate(
            model_input, max_output_tokens=body.max_output_tokens)
    except AIProviderError:
        raise HTTPException(status_code=502, detail="AI provider request failed")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not isinstance(response, AIResponse):
        raise HTTPException(status_code=502, detail="AI provider returned an invalid response")
    if store is not None and conversation_id is not None:
        try:
            store.append_message(owner["owner_id"], conversation_id, "assistant", response.text)
        except ConversationStoreError:
            raise HTTPException(status_code=500, detail="Conversation response could not be saved")
    return {
        "reply": response.text,
        "provider": response.provider,
        "model": response.model,
        "response_id": response.response_id,
        "conversation_id": conversation_id,
    }


@app.get("/health")
def health():
    """Liveness only: confirms the HTTP process is responding."""
    return {"service": "ultron-api", "status": "ok"}


@app.get("/ready")
def readiness():
    """Readiness check that validates required auth configuration and persistence."""
    try:
        mode = auth_mode()
        if mode == "supabase":
            supabase_auth_service()
        core_service()
    except HTTPException as exc:
        raise HTTPException(status_code=503, detail="Backend dependencies are not ready") from exc
    except Exception as exc:
        # Do not expose connection strings, SQL errors, or provider details.
        raise HTTPException(status_code=503, detail="Backend dependencies are not ready") from exc
    return {"service": "ultron-api", "status": "ready", "auth_mode": mode}


@app.post("/v1/auth/login")
def login(body: LoginBody):
    if auth_mode() == "supabase":
        raise HTTPException(status_code=404, detail="Use Supabase Auth sign-in")
    try:
        return auth_service().login(body.username, body.password)
    except AuthenticationError:
        raise HTTPException(status_code=401, detail="Invalid username or password")


@app.post("/v1/auth/refresh")
def refresh(body: RefreshBody):
    if auth_mode() == "supabase":
        raise HTTPException(status_code=404, detail="Refresh through Supabase Auth")
    try:
        return auth_service().refresh(body.refresh_token)
    except AuthenticationError:
        raise HTTPException(status_code=401, detail="Refresh token expired or revoked")


@app.post("/v1/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: RefreshBody | None = None, owner: dict = Depends(current_owner)):
    if auth_mode() == "local" and body is not None:
        auth_service().logout(body.refresh_token)
    return None


@app.get("/v1/owner/me")
def owner_me(owner: dict = Depends(current_owner)):
    return {"owner_id": owner["owner_id"], "username": owner["username"], "role": "owner"}


@app.get("/v1/runtime")
def runtime_status(owner: dict = Depends(current_owner)):
    try:
        queue = dict(core_service().queue_health())
    except RuntimeError:
        queue = None
    if _worker_supervisor is None:
        return {"configured": False, "status": "not_configured", "queue": queue}
    return {"configured": True, **_worker_supervisor.health(), "queue": queue}


@app.get("/v1/skills")
def list_skills(owner: dict = Depends(current_owner)):
    root = Path(__file__).resolve().parents[1]
    try:
        registry = SkillRegistry(root, "skills/manifest.json")
    except SkillRegistryError:
        raise HTTPException(status_code=503, detail="Skill registry is unavailable or invalid")
    return {
        "review": registry.review_summary(),
        "skills": [
            {"name": entry.name, "description": entry.description,
             "status": entry.status, "scripts_executed": entry.scripts_executed}
            for entry in registry.list_skills()
        ],
    }


@app.get("/v1/credentials")
def list_credentials(owner: dict = Depends(current_owner)):
    return {"credentials": credential_vault().list_credentials()}


@app.post("/v1/credentials", status_code=status.HTTP_201_CREATED)
def store_credential(body: StoreCredentialBody, owner: dict = Depends(current_owner)):
    try:
        return credential_vault().store(body.name, body.secret_value)
    except VaultError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.delete("/v1/credentials/{credential_id}")
def revoke_credential(credential_id: str, owner: dict = Depends(current_owner)):
    if not credential_vault().revoke_credential(credential_id):
        raise HTTPException(status_code=404, detail="Credential not found or already revoked")
    return {"revoked": True, "credential_id": credential_id}


@app.get("/v1/credential-audit")
def credential_audit(owner: dict = Depends(current_owner)):
    return {"events": credential_vault().list_audit_events()}


@app.get("/v1/credential-grants")
def list_credential_grants(owner: dict = Depends(current_owner)):
    return {"grants": credential_vault().list_grants()}


@app.post("/v1/credential-grants", status_code=status.HTTP_201_CREATED)
def create_credential_grant(body: CredentialGrantBody, owner: dict = Depends(current_owner)):
    agent_ids = {agent["agent_id"] for agent in core_service().list_agents()}
    if body.agent_id not in agent_ids:
        raise HTTPException(status_code=404, detail="Agent not found")
    try:
        return credential_vault().grant(body.credential_id, body.agent_id, body.purpose, body.expires_at)
    except VaultError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.delete("/v1/credential-grants/{grant_id}")
def revoke_credential_grant(grant_id: str, owner: dict = Depends(current_owner)):
    if not credential_vault().revoke_grant(grant_id):
        raise HTTPException(status_code=404, detail="Credential grant not found")
    return {"revoked": True, "grant_id": grant_id}


@app.get("/v1/agents")
def list_agents(owner: dict = Depends(current_owner)):
    return {"agents": list(core_service().list_agents())}


@app.get("/v1/workspace-grants")
def list_workspace_grants(owner: dict = Depends(current_owner)):
    return {"grants": list(core_service().list_workspace_grants())}


@app.post("/v1/workspace-grants", status_code=status.HTTP_201_CREATED)
def create_workspace_grant(body: WorkspaceGrantBody, owner: dict = Depends(current_owner)):
    core = core_service()
    agents = {agent["agent_id"]: agent for agent in core.list_agents()}
    if body.source_agent_id not in agents or body.target_agent_id not in agents:
        raise HTTPException(status_code=404, detail="Source or target agent not found")
    operations = frozenset(body.operations)
    if not operations or not operations <= {"read", "write"}:
        raise HTTPException(status_code=422, detail="Operations must contain read and/or write only")
    if body.expires_at_epoch is not None and body.expires_at_epoch <= int(time.time()):
        raise HTTPException(status_code=422, detail="Grant expiry must be in the future")
    grant = WorkspaceGrant(
        grant_id=str(uuid4()),
        source_agent_id=body.source_agent_id,
        target_workspace_id=agents[body.target_agent_id]["workspace_id"],
        operations=operations,
        expires_at_epoch=body.expires_at_epoch,
    )
    try:
        core.add_workspace_grant(grant)
    except (ValueError, PolicyError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {
        "grant_id": grant.grant_id,
        "source_agent_id": grant.source_agent_id,
        "target_workspace_id": grant.target_workspace_id,
        "operations": sorted(grant.operations),
        "expires_at_epoch": grant.expires_at_epoch,
    }


@app.delete("/v1/workspace-grants/{grant_id}")
def revoke_workspace_grant(grant_id: str, owner: dict = Depends(current_owner)):
    if not core_service().revoke_workspace_grant(grant_id):
        raise HTTPException(status_code=404, detail="Workspace grant not found")
    return {"revoked": True, "grant_id": grant_id}


@app.post("/v1/tasks", status_code=status.HTTP_201_CREATED)
def create_task(body: CreateTaskBody, owner: dict = Depends(current_owner)):
    try:
        task = core_service().create_task(
            owner_request_id=str(uuid4()), agent_id=body.agent_id,
            capability=body.capability, action=body.action, input_data=body.input_data)
        return task_view(task)
    except (PolicyError, ValueError) as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/v1/tasks/{task_id}")
def get_task(task_id: str, owner: dict = Depends(current_owner)):
    try:
        return task_view(core_service().get_task(task_id))
    except (KeyError, ValueError):
        raise HTTPException(status_code=404, detail="Task not found")


@app.post("/v1/tasks/{task_id}/approval")
def approve_task(task_id: str, body: ApprovalBody, owner: dict = Depends(current_owner)):
    core = core_service()
    try:
        task = core.get_task(task_id)
        if task.approval_id is None:
            raise HTTPException(status_code=409, detail="This task does not require approval")
        signer = approval_signer()
        token = signer.issue(task_id=task.task_id, approval_id=task.approval_id,
            approved=body.approved, subject=owner["owner_id"])
        core.record_approval_token(token, signer)
        return task_view(task)
    except (PolicyError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.post("/v1/tasks/{task_id}/dispatch")
def dispatch_task(task_id: str, owner: dict = Depends(current_owner)):
    try:
        result = core_service().dispatch(task_id)
        return {"task_id": result.task_id, "agent_id": result.agent_id,
                "success": result.success, "output": dict(result.output), "error": result.error}
    except (PolicyError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail="Task not found")
