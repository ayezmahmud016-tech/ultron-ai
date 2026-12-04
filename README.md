# ULTRON AI

Private development repository for the ULTRON multi-agent assistant.

## Initial skill library

The initial curated skills are imported from the official [Anthropic Skills repository](https://github.com/anthropics/skills), pinned by the source URL in `skills/manifest.json`.

Imported skills are instruction packages, not executable agents. ULTRON must adapt their tool references to its own runtime before activation.

## Security

- Treat every imported skill as untrusted until reviewed.
- Do not execute bundled scripts during import.
- Run code only in a disposable, network-restricted sandbox with least privilege.
- Review dependencies, scripts, network access, filesystem access, and secret handling.
- Preserve upstream license notices.
- Never give a skill access to another agent's workspace or credentials by default.
- Require owner approval for new sensitive permissions and all destructive or financial actions.

## Layout

- `.ultron/skills/`: curated skill packages
- `skills/manifest.json`: source, version and review status
- `SECURITY.md`: import and activation policy


## Supreme Agent Core persistence (Phase 2 foundation)

The `ultron_core.persistence.SQLiteStore` adapter stores agent metadata, task records,
approval records, scoped workspace grants, results, and audit metadata. It does not
store adapters, credentials, or raw workspace files. Use a private database path and
appropriate operating-system access controls and encrypted backups.

This is not yet a distributed queue or authenticated owner-approval service. The
in-memory orchestrator is not automatically restored from this database; lifecycle
integration, crash-safe dispatch/recovery, signed approvals, and multi-process
coordination are subsequent milestones.

Run tests from the repository root:

```bash
python -m unittest discover -s tests -v
```


### Safe restart recovery

After a process restart, construct a new `SupremeAgentCore(store=SQLiteStore(...))`,
re-register the approved agent adapters, then call `restore_pending_state()`. Only
`planned` and `awaiting_approval` tasks are rehydrated. A task that was marked
`running` when the process stopped is deliberately not replayed because an external
side effect may already have occurred; it needs manual reconciliation. This avoids
blindly duplicating sends, publications, purchases, or other consequential operations.

The SQLite adapter and this recovery path are an early single-process foundation, not
a distributed, exactly-once job queue. Production deployment still needs authenticated
owner identity, signed one-time approvals, durable worker leases, concurrency controls,
database encryption/backup, and operational monitoring.


### Signed owner approvals (Phase 3 security primitive)

`ultron_core.approval_tokens.ApprovalTokenSigner` issues short-lived HMAC-SHA256
approval tokens and verifies their issuer, audience, task/approval IDs, decision,
subject, lifetime, signature, and nonce. The orchestrator consumes each nonce once;
when SQLite persistence is enabled, nonce consumption survives process restarts.

**Important:** this is an approval-token primitive, not a complete login system.
Only an authenticated backend route may call `issue()`, and it must first verify
the owner's identity and authorization for that task. Never expose the signing
secret or token-issuance method to an unauthenticated client.

Configure a random secret in the deployment secret manager/environment as
`ULTRON_APPROVAL_HMAC_SECRET` (at least 32 bytes). Generate one locally with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Do not commit the generated value. The API/session authentication layer, CSRF
protection, owner account recovery, key rotation, and deployment secret provisioning
remain to be implemented before production use.


### Dynamic specialist registration (Agent Factory foundation)

`AgentFactory` can create specialist registrations from a deployment-controlled catalog
of trusted runtime adapters. Each new agent receives its own workspace ID and only the
capabilities explicitly granted to that adapter. Unknown adapters and capability
escalation are rejected.

This does not download, install, import, or execute new skill code. A skill must first
pass source review, dependency review, sandbox tests, and owner permission review; only
then may the deployment register a corresponding trusted adapter. Agent creation is
currently an in-process operation, not a remote agent container or autonomous AI worker.


### Atomic worker leases (Phase 4 foundation)

SQLite now supports atomic task claims with bounded worker leases. Dispatch claims a task
before invoking its adapter and releases the lease after the result is persisted. A
competing worker cannot claim the same planned/approved task. Expired leases are exposed
for operator review; they do not trigger automatic replay. A task left in `running`
after a crash still requires reconciliation because the external side effect may have
already happened.

This is a single-database concurrency primitive, not yet a distributed worker service.
Production still needs a supervised worker process, bounded concurrency, heartbeats,
cancellation, timeout handling, queue monitoring, and operator tooling.


## Owner Authentication and HTTP API (Phase 5 foundation)

The first authenticated API service is in `ultron_api/main.py`:

- `GET /health` — non-sensitive service health check.
- `POST /v1/auth/login` — owner login; returns a short-lived signed bearer token and opaque refresh token.
- `POST /v1/auth/refresh` — rotates the refresh token; the previous token becomes unusable.
- `POST /v1/auth/logout` — revokes the supplied refresh token and requires a valid access token.
- `GET /v1/owner/me` — returns the authenticated owner profile.

Passwords are hashed with scrypt and random salts. Refresh tokens are stored only as SHA-256 hashes. Access tokens are HMAC-SHA256 signed and short-lived. Public self-registration is intentionally disabled; bootstrap creates only the first owner account. This is an initial single-owner authentication foundation, not yet a complete production identity platform (no MFA, account recovery, multi-owner roles, distributed rate limiting, or device management yet).

### Local development

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

Set secrets in the local environment (never commit them):

```bash
# Generate separate random secrets locally and place them in your secret manager.
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Configure these environment variables before starting:

- `ULTRON_AUTH_SIGNING_SECRET` — random secret, at least 32 bytes.
- `ULTRON_BOOTSTRAP_USERNAME` — initial owner username.
- `ULTRON_BOOTSTRAP_PASSWORD` — initial owner password, at least 12 characters.
- `ULTRON_AUTH_DB` — private database path (defaults to `data/ultron-auth.sqlite3`).

Start the API:

```bash
uvicorn ultron_api.main:app --host 127.0.0.1 --port 8000
```

OpenAPI docs are available at `/docs` in local development. For deployment, use HTTPS behind a trusted reverse proxy, keep the service private until TLS and firewall rules are configured, and store secrets in a deployment secret manager. Do not put refresh tokens in browser localStorage; clients must use OS-protected secure storage. Do not expose the bootstrap password or signing secret to mobile/desktop clients.

The API currently authenticates the owner and exposes the owner profile; agent/task control routes and mobile/desktop clients are subsequent integration work.


### Authenticated agent and task API routes (Phase 6 foundation)

The API now also exposes owner-authenticated routes:

- `GET /v1/agents` — list safe metadata for agents registered by the trusted deployment.
- `POST /v1/tasks` — create a task for a registered agent; capability checks remain in the core.
- `GET /v1/tasks/{task_id}` — inspect task status.
- `POST /v1/tasks/{task_id}/approval` — record the authenticated owner's decision using a short-lived signed, one-time approval token.
- `POST /v1/tasks/{task_id}/dispatch` — dispatch only when core policy and approval requirements pass.

The default API process starts with an empty agent registry. A deployment must inject a configured core with reviewed adapters using `configure_core(core, signer)`; arbitrary code, skill uploads, shell access, and adapter registration are deliberately not exposed as public API endpoints. The default core database path is `ULTRON_CORE_DB` (or `data/ultron-core.sqlite3`).

These are API integration foundations, not a deployed public service. Before remote exposure, add rate limiting, MFA, refresh-token reuse detection, CSRF protections for browser clients, TLS, device/session management, and production observability.

## Supervised worker runtime (Phase 7 foundation)

`ultron_core.runtime.WorkerSupervisor` adds a bounded, in-process worker pool:
- Polls the core for planned tasks and approved tasks.
- Dispatches work concurrently up to a configured limit (1–32 workers).
- Uses the existing atomic SQLite task claim before adapter execution.
- Reports worker health counters without exposing task payloads or exception text.
- Requires a SQLite-backed core; the runtime refuses to start against an in-memory core.

The runtime is created and started only by trusted deployment bootstrap code, after reviewed adapters and agent registrations have been loaded. The public API does not accept adapter code or start arbitrary workers. An authenticated `GET /v1/runtime` endpoint reports whether a supervisor has been configured, its health, and safe queue metrics (task counts by status, active/expired leases, and oldest pending age).

Example trusted bootstrap (illustrative; supply only reviewed adapter objects from deployment code):

```python
import os
from ultron_core import AgentBlueprint, AgentFactory, ApprovalTokenSigner, SupremeAgentCore
from ultron_core.persistence import SQLiteStore
from ultron_core.runtime import build_supervisor
from ultron_api.main import configure_core, configure_worker_supervisor

core = SupremeAgentCore(store=SQLiteStore(os.environ["ULTRON_CORE_DB"]))
factory = AgentFactory(
    core,
    trusted_adapters={"reviewed_adapter": ReviewedAdapter()},
    adapter_capabilities={"reviewed_adapter": frozenset({"research"})},
)
factory.create(AgentBlueprint(
    agent_id="research", display_name="Research Agent",
    adapter_key="reviewed_adapter", capabilities=frozenset({"research"}),
))
core.restore_pending_state()  # only planned/approved tasks; running tasks are never replayed
configure_core(core, ApprovalTokenSigner(os.environ["ULTRON_APPROVAL_HMAC_SECRET"]))
configure_worker_supervisor(build_supervisor(core, max_workers=4), start=True)
```

`ReviewedAdapter` above is a deployment-owned class, not an automatically downloaded skill. No real adapter is bundled or registered by default, so a clean API install reports `not_configured` and performs no background work.

This is a single-host, in-process worker foundation, not a production distributed queue. A worker process crash may leave a task in `running`; ULTRON deliberately does not replay it automatically because a side effect may already have happened. Operators must reconcile it before retrying. Hard cancellation of an executing Python thread, distributed leases/heartbeats, automatic process restart, durable event streaming, metrics/alerts, and production deployment orchestration remain future work. A graceful shutdown waits for active adapter calls; adapter implementations must enforce their own network and operation timeouts.

## Imported skill registry (Phase 8 foundation)

`ultron_core.skill_registry.SkillRegistry` validates the curated `skills/manifest.json` inventory without importing or executing any skill code. It checks repository-relative paths, file presence, HTTPS source URLs, matching skill frontmatter, unique names, and the staged review status.

The authenticated `GET /v1/skills` endpoint exposes a safe inventory and review summary. The current seven upstream instruction packages remain `staged-review-required`; the registry explicitly reports `activation_enabled: false`. They can be read as guidance during development, but they are not live agents, executable plugins, or runtime capabilities. Activation requires a separate security review and trusted adapter implementation.

## Per-agent isolated workspaces (Phase 9 foundation)

`ultron_core.workspace.WorkspaceManager` provides a narrow file interface for each agent:
- Each agent gets a separate directory under a deployment-configured workspace root.
- `WorkspaceHandle` exposes only that agent's own read, write, and list operations.
- Cross-agent reads/writes require an explicit `WorkspaceGrant` enforced through the Supreme Agent core's existing permission policy.
- Relative paths reject traversal, absolute paths, hidden/system files, and symbolic links.
- Writes use private file permissions and atomic replacement; configurable file-size limits apply.
- The workspace API does not expose arbitrary host paths, shell commands, or credentials.

Example after registering agents:
```python
manager = core.create_workspace_manager("/var/lib/ultron/workspaces")
research_workspace = WorkspaceHandle(manager, "research-agent")
research_workspace.write_text("reports/summary.txt", "Draft findings")
```

The workspace root must be owned by the ULTRON service account and excluded from public web roots. This is an application-level file boundary, not an OS/container security boundary. Run untrusted or third-party adapters in separate OS processes/containers with restricted mounts and credentials before production use. Do not mount the repository, host home directory, or secret store into agent workspaces.

### Owner-managed workspace permissions

The owner-authenticated API now supports:
- `GET /v1/workspace-grants` — inspect active grant records.
- `POST /v1/workspace-grants` — grant one registered agent read and/or write access to another registered agent's workspace, optionally with an expiry epoch.
- `DELETE /v1/workspace-grants/{grant_id}` — revoke a grant immediately.

Grant creation checks that both agents are registered and accepts only `read` and/or `write`. Grants are persisted and restored by the core. The API is an owner control surface; adapters do not receive grant-management authority. Expired grants remain visible for audit but no longer authorize access.

Adapters that need file access may implement `run_with_context(payload, *, workspace)`. After a workspace manager is configured on the core, dispatch supplies a `WorkspaceHandle` bound to that adapter's own agent ID. Existing `run(payload)` adapters remain compatible and receive no workspace object. The handle does not expose the workspace root or another agent's handle.


## Encrypted Credential Vault and Permission Broker (Phase 10 foundation)

\`ultron_core.credential_vault.CredentialVault\` stores service credentials using Fernet authenticated encryption. The key is supplied out-of-band through \`ULTRON_VAULT_ENCRYPTION_KEY\`; encrypted values and metadata are stored in a separate SQLite database configured by \`ULTRON_VAULT_DB\` (default \`data/ultron-vault.sqlite3\`). Generate a key locally:

\`\`\`bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
\`\`\`

Never commit the key, place it in task payloads, or send it to an agent as configuration. Back it up separately using a deployment secret manager. Losing the key makes existing credentials unrecoverable; key rotation requires a planned re-encryption migration.

Owner-authenticated endpoints:
- \`POST /v1/credentials\` — encrypt and store a named credential; returns its ID and metadata only.
- \`GET /v1/credentials\` — list metadata, never secret values.
- \`DELETE /v1/credentials/{credential_id}\` — revoke the credential and all its grants.
- \`POST /v1/credential-grants\` — grant one registered agent access to one credential for one exact purpose, optionally expiring.
- \`GET /v1/credential-grants\` and \`DELETE /v1/credential-grants/{grant_id}\` — inspect and revoke grants.

Trusted adapter code may call \`resolve_for_agent(credential_id, agent_id, purpose)\`. Access is denied unless the exact agent, credential and purpose have an active grant. No HTTP endpoint reveals decrypted values. This is a broker primitive: adapters must be explicitly wired to it by trusted deployment code; the generic worker does not inject credentials automatically. Use HTTPS, request-body redaction, restricted database permissions, encrypted backups, and a production secret manager before remote use. Do not send credentials through chat or commit them to Git.

Credential events are recorded in a metadata-only audit trail (store, grant, allowed/denied access, and revocation). The audit never records decrypted values. The owner-only `GET /v1/credential-audit` endpoint exposes this history.


## Agent Credential Integration Layer

The orchestration core can be wired to a \`CredentialVault\` with \`core.configure_credential_vault(vault)\` (or through the API deployment helper \`configure_credential_vault(vault)\`). For adapters that need runtime context, implement \`run_with_context(payload, context)\`. The context binds the registered agent ID and exposes a narrow \`context.credentials.get(credential_id, purpose)\` method. The vault checks the exact agent/credential/purpose grant on every retrieval; no secret is copied into the task payload.

Existing \`run(payload)\` adapters remain supported and receive no credential interface. Context-aware adapters may also accept \`workspace\` and/or \`credentials\` keyword parameters for compatibility. Keep secret values in process memory only for the shortest possible operation. Never return them in adapter output, exceptions, task results, logs, traces, or audit events. The Python in-process boundary is a capability boundary for trusted adapter code, not a sandbox against malicious Python; use isolated processes/containers and an external secret broker for untrusted adapters. The API accepts secrets only over a protected authenticated HTTPS connection; request-body and error logging must be redacted by the deployment.



## Process-isolated adapter execution (Phase 11 foundation)

`ultron_core.process_isolation.ProcessIsolatedAdapter` runs a deployment-allow-listed,
importable adapter factory in a fresh child process. Only JSON-serializable task data
and JSON results cross the process boundary. The runner enforces payload/result size
limits, a bounded execution timeout, and hard termination (terminate, then kill when
available) if the worker does not stop. Factory paths come only from trusted deployment
configuration; task payloads and public API clients cannot select Python imports.

Example trusted deployment configuration:

```python
from ultron_core.process_isolation import ProcessIsolatedAdapter

trusted_factories = {
    "reporting": "my_deployment.adapters:ReportingAdapter",
}
adapter = ProcessIsolatedAdapter(
    "reporting",
    allowed_factories=trusted_factories,
    timeout_seconds=45,
)
```

This wrapper currently implements the plain `run(payload)` adapter contract. It does
not pass workspace handles or plaintext credentials into the child process. Do not put
secrets in task payloads. A separate authenticated credential broker and workspace
mount strategy are required before process-isolated adapters can use those resources.

**Security boundary:** a child process is not a complete sandbox. Unless deployment
uses separate OS identities or containers, the child may still inherit the service
account's filesystem and network authority. Production isolation must additionally
apply OS/container restrictions: non-root identity, read-only/minimal mounts, private
per-agent writable workspace, network egress policy, CPU/memory/process limits,
restricted environment variables, and an external secret broker. The current
implementation is a hard-timeout/process-separation primitive, not a claim of hostile
code containment. The in-process `run_with_context` credential integration remains
for trusted adapters only; use the process wrapper only for adapters that do not need
that context until brokered IPC is implemented.


## Verified adapter catalog (Phase 12 foundation)

`ultron_core.verified_adapters.VerifiedAdapterCatalog` adds a deployment-controlled
allowlist that pins each adapter factory path to the SHA-256 digest of its Python
module source. It verifies that the module resolves inside configured trusted roots
and rejects unknown adapter keys, missing modules, source outside those roots, and
hash mismatches before constructing a process-isolated adapter.

The manifest is supplied by trusted deployment code, not by task payloads or API
clients. This check covers the adapter's primary module file only; it does not hash
all imported dependencies or eliminate a time-of-check/time-of-use race if deployment
files remain writable. Use immutable, read-only deployment images and pin dependency
artifacts as well. This is integrity verification, not a complete sandbox or supply
chain attestation.


## Per-agent container policy (Phase 13 foundation)

`ultron_core.container_policy.docker_agent_args` builds a restrictive Docker CLI
argument list for a single agent container. Defaults include a read-only root
filesystem, all Linux capabilities dropped, no-new-privileges, non-root UID/GID,
bounded CPU, memory/swap, process count and file descriptors, a small noexec/nosuid
temporary filesystem, one dedicated writable workspace, and `--network=none`.
Network access is opt-in. Additional mounts are read-only.

This is policy generation only: ULTRON does not launch or supervise Docker through
this module yet. Deployment must pin images by digest, use a hardened Docker/ container
runtime, apply host-level resource and syscall controls (seccomp/AppArmor or SELinux),
provide a per-agent workspace, enforce wall-clock timeout and cleanup, and keep
credentials out of environment variables, task payloads, and mounts. The configured
timeout value is a policy input for the future supervisor; the generated Docker
arguments do not enforce wall-clock time by themselves. Windows host path handling
and Docker Desktop behavior require platform-specific validation before production use.


## Secure credential broker for isolated agents (Phase 14)

`ultron_core.credential_broker.UnixCredentialBroker` adds a Linux-only parent-side
credential broker over a private Unix-domain socket. A ticket is bound to one child
PID, registered agent ID, credential ID, purpose, short expiry and one-use nonce.
Linux `SO_PEERCRED` checks the connecting process PID; the vault independently
enforces the exact agent/credential/purpose grant and its expiry/revocation. Replayed,
expired, mismatched or unauthorized requests are denied with generic errors. Secrets
are not placed in task payloads, command-line arguments, or environment variables.
The secret is returned only over the local socket to the authorized process.

The broker requires Linux `SO_PEERCRED`; Windows named-pipe transport is not yet
implemented. The deployment must deliver the one-use ticket to the child over a
private inherited IPC channel, never through logs, task payloads, CLI arguments or
environment variables. Keep the socket in a service-owned directory with restrictive
permissions. Use a distinct unprivileged OS/container identity for each agent and
restrict ptrace/process inspection: PID verification alone does not stop a same-UID
process from inspecting another process on a permissive host. This module is a
broker primitive and is not yet wired into `ProcessIsolatedAdapter` or Docker
execution. It does not make a same-UID Python process a complete security sandbox.


## Digest-pinned Docker execution supervisor (Phase 15 foundation)

`ultron_core.docker_supervisor.DockerExecutionSupervisor` is a trusted deployment-side
runner that launches a fixed container command with an immutable SHA-256 image digest.
It uses an argument array with `shell=False`, a per-agent workspace beneath a configured
workspace root, the restrictive flags from `container_policy.py`, bounded JSON input
and output, a wall-clock timeout, and best-effort container kill/removal on timeout.
Task payloads cannot choose the image, command, Docker executable or workspace root.
No credentials are injected into environment variables, CLI arguments or workspace
mounts. The Docker daemon itself is privileged and must be accessible only to trusted
deployment code; never expose Docker socket access to agents or public API clients.

This runner currently accepts JSON input on container stdin and expects one JSON object
on stdout. Configure a small dedicated agent entrypoint in the pinned image. Docker
daemon availability, image signature/provenance verification, host AppArmor/SELinux
and seccomp profiles, per-agent OS identity, log/metrics collection, and production
orchestration remain deployment responsibilities. The runner is not yet registered
automatically by the Supreme Agent runtime, and it does not yet connect the credential
broker to containers. The Linux Unix-socket credential broker is a separate primitive;
a future container integration must use a broker transport accessible only to that
container identity, not mount the vault or pass secrets as environment variables.


## Secure container-agent runtime integration (Phase 16)

`ultron_core.container_adapter.DockerAgentAdapter` binds one fixed agent ID and
one direct child workspace directory to a trusted `DockerExecutionSupervisor`.
Register this adapter through the existing `AgentFactory` trusted adapter catalog,
then use the existing SQLite-backed `WorkerSupervisor` to poll and dispatch tasks.
The adapter contract is deliberately the simple `run(payload)` form, so the
orchestrator does not hand an in-process credential or workspace object to container
code. Task payloads cannot override the agent identity, workspace, image, command,
Docker executable, or network policy.

Example deployment wiring (run only in trusted bootstrap code):

```python
import os
from pathlib import Path
from ultron_core import (
    AgentBlueprint, AgentFactory, DockerAgentAdapter,
    DockerExecutionSupervisor, WorkerSupervisor,
)
from ultron_api.main import configure_core, configure_worker_supervisor

workspace_root = Path("/srv/ultron/workspaces")
workspace_root.mkdir(parents=True, exist_ok=True)
docker = DockerExecutionSupervisor(
    image="registry.example/ultron-agent@sha256:" + os.environ["ULTRON_AGENT_IMAGE_SHA256"],
    command=("python", "-m", "agent_entrypoint"),
    workspace_root=workspace_root,
)
adapter = DockerAgentAdapter(
    "research-agent", docker, workspace_root=workspace_root,
)
factory = AgentFactory(
    core,
    trusted_adapters={"research-container": adapter},
    adapter_capabilities={"research-container": frozenset({"research"})},
)
factory.create(AgentBlueprint(
    agent_id="research-agent",
    display_name="Research Agent",
    adapter_key="research-container",
    capabilities=frozenset({"research"}),
))
configure_core(core)
configure_worker_supervisor(WorkerSupervisor(core), start=True)
```

The example is a deployment pattern, not an active installation. Provide a real
64-character image digest and an initialized persistent `core` before use. The
workspace host permissions must be deliberately configured so the non-root
container UID can access only its own workspace while the service retains required
access. Validate UID/GID mapping on the target Docker/rootless-Docker host; do not
solve permission errors by running agents as root or making workspaces world-writable.

The Docker supervisor drains stdout with a hard in-memory output bound and uses
valid Docker kill/removal commands on timeout or overflow. Phase 17 adds an optional
per-execution credential socket for Linux containers when a trusted deployment
explicitly supplies the vault. Windows container runtime and named-pipe transport
remain future work.


## Container credential authorization gate (Phase 17)

`ContainerCredentialGate` enforces a fixed agent ID, container ID, expected Linux
UID/GID, and a trusted peer-to-container membership verifier before resolving the
vault's exact credential/agent/purpose grant. The per-execution broker below uses
this gate after checking Linux `SO_PEERCRED` and the live Docker cgroup identity.
Missing or unsupported host identity information fails closed.



## Per-execution container credential bridge (Phase 17 implementation)

When a trusted deployment supplies \`credential_vault=\` to
\`DockerExecutionSupervisor\`, each container execution gets a fresh Unix-domain
socket in a private temporary directory. The supervisor bind-mounts only that socket
at \`/tmp/ultron-credentials.sock\` inside the container. It is not mounted into the
agent workspace, and no ticket or credential is placed in stdin, environment
variables, command arguments, or task payloads.

The host broker fixes the registered agent ID, obtains the connecting process PID,
UID and GID using Linux \`SO_PEERCRED\`, reads the full container ID from Docker's
cidfile, and checks that the host PID's \`/proc/<pid>/cgroup\` contains that exact
Docker ID before calling the vault's exact agent/credential/purpose grant check.
The container entrypoint can request a secret using
\`ContainerCredentialClient.get(credential_id, purpose)\`. The secret exists in
that requesting process and the broker response only; it must never be logged or
included in task output. The endpoint closes after the container execution.

Example trusted deployment setup:

\`\`\`python
vault = CredentialVault(vault_db_path, encryption_key)
docker = DockerExecutionSupervisor(
    image=pinned_image,
    command=("python", "-m", "agent_entrypoint"),
    workspace_root=workspace_root,
    credential_vault=vault,
)
\`\`\`

This is Linux-only and requires standard rootful Docker UID/GID mapping where the
container process runs as 65532:65532. Rootless Docker, user-namespace remapping,
nonstandard cgroup layouts/drivers, and hosts where the host process cannot inspect
container cgroups are not supported by this default verifier and must fail closed.
Validate the exact Docker/cgroup behavior on the deployment host before enabling
credential grants. The socket is mode 0666 because the container's non-root UID
must connect; its parent directory is mode 0700 and the socket is bind-mounted into
only one container. All processes within that container share this trust boundary.
Do not mount the Docker socket, vault database, or encryption key into an agent.

The broker tests use an injected membership verifier to test authorization logic;
they do not prove the host's actual Docker cgroup configuration. The full Docker
credential path has not yet been exercised against a live Docker daemon. Credentials
remain disabled unless a deployment explicitly supplies the vault and creates exact
credential grants.


## Container broker process-liveness hardening (Phase 18)

The per-container broker now requires Linux \`pidfd_open\` in addition to
\`SO_PEERCRED\`. It pins the connecting process with a pidfd, checks that the process
is still alive before authorization and again before preparing the secret response,
and closes the pidfd after the request. This reduces PID-reuse ambiguity between
reading peer credentials and checking the container cgroup. Broker responses also
reject secrets larger than 60 KB, and each request remains bounded by a small
newline-delimited JSON limit and socket timeout.

This requires a Linux kernel with pidfd support (Linux 5.3 or newer) and a Python
runtime exposing \`os.pidfd_open\`. Unsupported systems fail closed rather than
falling back to PID-only authorization. The pidfd does not replace cgroup membership
verification, the vault's exact grant check, or the per-container socket boundary.


## Container credential host preflight (Phase 19)

\`inspect_container_credential_host()\` checks Linux, \`SO_PEERCRED\`, \`pidfd_open\`,
readable host \`/proc/self/cgroup\`, Docker daemon availability, supported Docker
cgroup drivers/versions, and rejects Docker security modes identified as rootless or
user-namespace remapped. \`require_container_credential_host()\` raises a generic
preflight error if any required check fails.

The \`DockerExecutionSupervisor\` now runs this preflight automatically on the first
task execution whenever a credential vault is configured. If the host is unsupported
or Docker cannot be inspected, the container is not launched and credentials are
not exposed. The successful report is cached for that supervisor instance; restart
the deployment to re-run preflight after changing Docker or host configuration.

Preflight is a compatibility check, not proof that every container cgroup is correct.
At request time the broker still checks the actual peer PID against the full Docker
container ID and exact UID/GID. Any mismatch is denied. Rootless Docker and user
namespace remapping remain unsupported by the default configuration.


## Real AI provider and authenticated chat (Phase 20 foundation)

\`ultron_core.ai_provider.OpenAIResponsesProvider\` connects ULTRON to the official
OpenAI Python SDK and Responses API. It uses a Bangla-first system persona aligned
with \`docs/IDENTITY_AND_VOICE.md\`, bounded input/output sizes, configurable timeouts
and retries, generic redacted provider errors, and \`store=False\` on each response.
The provider does not receive external tools, so it cannot independently send
messages, access accounts, run commands, or perform business actions.

Install dependencies from \`requirements.txt\`. Configure these values only in the
server's environment or secret manager:

- \`ULTRON_OPENAI_API_KEY\` — API key; never commit it or send it through chat.
- \`ULTRON_OPENAI_MODEL\` — optional model override; default is \`gpt-6.2-astra\`.
- \`ULTRON_OPENAI_TIMEOUT_SECONDS\` — optional request timeout; default 45 seconds.
- \`ULTRON_OPENAI_MAX_RETRIES\` — optional retry count; default 1, maximum 3.

In trusted deployment bootstrap code:

\`\`\`python
from ultron_api.main import configure_openai_provider

configure_openai_provider()
\`\`\`

The owner-authenticated \`POST /v1/chat\` endpoint accepts a message and optional
output-token limit. It returns the model reply and provider/model/response metadata.
The endpoint is single-turn at this stage; persistent conversation history,
streaming to the mobile client, speech input/output, specialist tool calling,
Supreme Agent task routing, and live deployment are subsequent phases.

OpenAI API usage is billed separately from a ChatGPT subscription and requires an
API key with model access and billing configured. See the official
[OpenAI Python SDK](https://developers.openai.com/api/reference/python) and
[Responses API reference](https://developers.openai.com/api/reference/python/resources/responses/methods/create).


## Encrypted conversation history and owner-scoped sessions (Phase 21)

\`ConversationStore\` stores conversation metadata in SQLite and encrypts every message
body with Fernet before writing it to disk. Each conversation is bound to the
authenticated owner ID. Listing returns metadata only; message reads, appends and
deletion all enforce owner scope. Only user and assistant messages are stored.
Conversation bodies are decrypted only when the authenticated owner requests history
or when ULTRON builds recent context for a new turn.

To enable local encrypted history, generate a separate Fernet key and configure it
in the server's secret manager/environment:

\`\`\`bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
\`\`\`

- \`ULTRON_CONVERSATION_ENCRYPTION_KEY\` — required to enable persistent history.
- \`ULTRON_CONVERSATION_DB\` — optional database path; defaults to
  \`data/ultron-conversations.sqlite3\`.

When this key is configured, \`POST /v1/chat\` creates a conversation if no
\`conversation_id\` is supplied, stores the user and assistant messages encrypted,
and includes up to the 20 most recent prior turns in the next model request.
Without the key or an injected store, chat remains single-turn and no local
conversation history is saved.

Owner-authenticated endpoints:
- \`POST /v1/conversations\` — create an empty conversation.
- \`GET /v1/conversations\` — list the owner's conversations and message counts.
- \`GET /v1/conversations/{conversation_id}/messages\` — read up to 100 messages.
- \`DELETE /v1/conversations/{conversation_id}\` — delete one of the owner's conversations.

SQLite secure-delete and WAL truncation are attempted on deletion, but encrypted
database backups and filesystem snapshots have their own retention lifecycle. Losing
the conversation key makes stored messages unrecoverable. Keep this key separate
from the vault key, restrict database permissions, and never commit either key.


The provider sets the Responses API \`store=False\` to avoid storing response objects
for later retrieval. This is not a promise of zero data retention: the provider's
applicable API data controls, abuse-monitoring retention, and organization settings
still govern processing. Review the provider's current data controls before sending
sensitive business or personal information.


## GPT-Live voice session bridge (Phase 22 foundation)

\`OpenAILiveVoiceProvider\` creates a server-owned GPT-Live 1.1 WebRTC session.
The authenticated \`POST /v1/voice/session\` endpoint accepts the mobile/browser
client's SDP offer, sends it to the OpenAI Live API using the server-only API key,
and returns the session ID and SDP answer. The long-lived API key is never sent
to the device. The session is configured with the ULTRON voice persona, a
selectable approved built-in voice (default \`marin\`), a privacy-preserving
hashed owner safety identifier, and \`store=False\`.

Configure the provider in trusted server bootstrap:

\`\`\`python
from ultron_api.main import configure_live_voice_from_environment

configure_live_voice_from_environment()
\`\`\`

- \`ULTRON_OPENAI_API_KEY\` — server-only OpenAI API key.
- \`ULTRON_LIVE_MODEL\` — currently fixed to \`gpt-live-1.1\`.
- \`ULTRON_LIVE_VOICE\` — optional approved voice name; defaults to \`marin\`.

The client must create a WebRTC peer connection, capture microphone audio only
after the owner grants OS permission, send its SDP offer to ULTRON, apply the
returned SDP answer, and play the remote audio track. The Android/browser WebRTC
client, reconnect/close lifecycle, background microphone service, wake-word
handling, and audio-session UI have not yet been implemented.

This voice session is conversational only. It has no tools or backend delegation
connected yet, so it cannot access CRM, messages, files, cameras, device controls,
payments, or execute tasks. It is explicitly instructed not to claim actions.
Bangla-first behavior is prompted, but the default built-in voice is not a
Bangla-specific voice; test Bangla pronunciation and naturalness before choosing
a production voice. All spoken output must be disclosed as AI-generated.
GPT-Live sessions are billed by duration; any later backend model/tool work is
billed separately. See the official
[GPT-Live guide](https://developers.openai.com/api/docs/guides/live),
[session management](https://developers.openai.com/api/docs/guides/live-conversations),
and [Live API reference](https://developers.openai.com/api/reference/python/resources/live/methods/create).


## Live voice session ownership and shutdown (Phase 23)

ULTRON records each created Live session ID against the authenticated owner in a
private SQLite registry. If the registry cannot record a newly created session,
the API attempts to hang it up instead of returning an untracked session. Owners
can list their active sessions with \`GET /v1/voice/sessions\` and end one with
\`DELETE /v1/voice/session/{session_id}\`. A different owner receives not-found and
cannot terminate another owner's session. The registry stores session metadata only,
not SDP or audio.

The mobile client should call the hangup endpoint when the user ends a voice
conversation or signs out, and should also close its local WebRTC peer connection.
Unexpected network loss can leave a registry entry until manually reconciled; a
production deployment still needs stale-session reconciliation, distributed rate
limits, and monitoring of provider-side session usage.


## Supabase PostgreSQL foundation (Phase 18)

The Supabase project now has an internal `ultron` schema for durable ULTRON metadata:
owners, agents, workspaces, tasks, approvals, workspace grants, task results, worker
leases, approval nonces, credential metadata/grants, encrypted-memory records, and
audit events.

Security boundary:
- The `ultron` schema is not exposed to the Supabase Data API.
- `anon` and `authenticated` have no schema usage or table privileges.
- Only the trusted backend `service_role` has schema access and explicit table policies.
- RLS is enabled on every table; Supabase security advisor returned no findings after
  the backend-only policies were applied.
- `public.rls_auto_enable()` remains installed as the database's DDL event trigger,
  but execute privileges were revoked from `public`, `anon`, and `authenticated`.
- Credential secret values are not stored in this schema. The existing encrypted
  credential vault remains a separate component; only metadata and grants are modeled.
- Memory content is represented as ciphertext, not plaintext.

Migrations are in `supabase/migrations/`. The schema is currently empty of owner,
agent, and task records. This is a database foundation only: the FastAPI service still
uses its existing SQLite stores until a separately tested PostgreSQL repository adapter
and migration/cutover are implemented. Do not place a Supabase service-role key in
GitHub, the Android app, or a browser bundle. Supply it only to the trusted backend
through a secret manager/environment variable.


## PostgreSQL persistence adapter (Phase 19)

The API can now opt into the private Supabase PostgreSQL schema for Supreme Agent Core
metadata. When `ULTRON_DATABASE_URL` is absent, the existing SQLite store remains the
default. When it is present, the API selects `PostgresStore` and derives the owner
partition from the single active owner in the existing local auth database (or uses an
explicit `ULTRON_OWNER_ID` override).

The adapter covers agent/workspace registration, tasks, approvals, task results,
workspace grants, one-time approval nonce hashes, task leases, audit events, pending
recovery queries, and queue health. Approval nonces are SHA-256 hashed before storage.
All queries are owner-scoped; the schema is private and RLS remains enabled.

### Backend database role setup

A non-login privilege group `ultron_backend` has been created and granted only the
required `ultron` schema/table/sequence privileges. Its RLS policies are scoped to
`service_role` and `ultron_backend`. Do not connect the application as the database
superuser or use a Supabase API key as a PostgreSQL password.

Before enabling PostgreSQL in a deployed backend, create a dedicated login role as a
member of `ultron_backend` using a strong password generated and stored outside GitHub.
For example, run this in the Supabase SQL Editor after replacing the placeholder with a
new unique secret, then store that same secret only in the backend's secret manager:

```sql
create role ultron_app login in role ultron_backend password 'REPLACE_WITH_A_NEW_RANDOM_SECRET';
```

Use the project's direct PostgreSQL connection for a persistent backend where IPv6 is
available, or the Supavisor session pooler for an IPv4-only persistent backend. Require
TLS. The connection URL belongs only in the backend's `ULTRON_DATABASE_URL` secret.
Supabase documents direct connections for persistent servers and session pooling for
persistent IPv4-only clients.

### Safe activation and current limits

- The adapter is opt-in and has not been activated in a deployed API; no database
  password or connection URL has been supplied to the repository.
- Existing SQLite auth, credential vault, conversation store, live-session registry,
  and any other SQLite components are not migrated by this adapter.
- The API currently supports one active owner identity; multi-owner isolation requires
  a separate request-scoped core/runtime design before enabling multiple accounts.
- Running-task crash recovery remains conservative: interrupted external actions are
  not replayed automatically.
- A real PostgreSQL integration test requires a dedicated login URL supplied through
  `ULTRON_TEST_DATABASE_URL`; configuration tests run without database credentials.


## Supabase Auth integration (Phase 20)

The API supports an opt-in `ULTRON_AUTH_MODE=supabase` deployment mode. In this
mode, every protected API request sends the supplied bearer access token to this
project's Supabase Auth `/auth/v1/user` endpoint over HTTPS. Supabase validates
the session and returns the authenticated user. ULTRON then requires the returned
UUID to match `ULTRON_SUPABASE_OWNER_SUBJECT`; a different signed-in user is
rejected even if their editable user metadata claims an administrator role.
Authorization does not trust `user_metadata`.

The owner mapping is explicit and single-owner:
- `ULTRON_OWNER_ID` — stable ULTRON owner partition identifier.
- `ULTRON_SUPABASE_OWNER_SUBJECT` — the UUID of the one Supabase Auth user allowed
  to control this ULTRON instance.
- `SUPABASE_URL` — project URL (HTTPS origin).
- `SUPABASE_PUBLISHABLE_KEY` — publishable key used only as the public API key
  header when asking Supabase Auth to validate a bearer token. It is not a service
  role or secret key.
- `ULTRON_DATABASE_URL` — dedicated PostgreSQL login URL for the trusted backend.

When Supabase mode is selected, PostgreSQL is mandatory. The backend binds the
configured Auth UUID to `ultron.owners.auth_subject` and refuses startup/use if
that owner row is already bound to another subject or is disabled. The existing
local `/v1/auth/login` and `/v1/auth/refresh` endpoints are disabled in this mode;
mobile/web clients must sign in and refresh through Supabase Auth, then send the
Supabase access token as the ULTRON API bearer token. `/v1/auth/logout` does not
revoke Supabase sessions; clients must call Supabase Auth sign-out/refresh-session
APIs themselves.

Example backend-only environment:
```env
ULTRON_AUTH_MODE=supabase
SUPABASE_URL=https://wllqetfniynsqwvbvffj.supabase.co
SUPABASE_PUBLISHABLE_KEY=<your project publishable key>
ULTRON_SUPABASE_OWNER_SUBJECT=<your Supabase Auth user UUID>
ULTRON_OWNER_ID=<stable ULTRON owner ID>
ULTRON_DATABASE_URL=<dedicated TLS PostgreSQL connection URL>
```

Do not commit environment files or credentials. Never use a Supabase secret/service
role key as the publishable key, database password, or mobile-app credential. The
current implementation validates sessions with the Auth user endpoint on each
request, including projects still using legacy HS256 signing keys. This favors
correctness and compatibility over latency; monitor Auth request latency and add a
carefully bounded verifier cache only if later required. Multi-owner accounts,
MFA policy enforcement for privileged actions, session revocation propagation,
and client-side Supabase sign-in UI remain separate work. No Supabase user was
created and no production backend was switched over by this code change.
