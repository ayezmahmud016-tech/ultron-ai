# ULTRON Supreme Agent Core

Status: Phase 1 foundation specification. This is not a production runtime, LLM, device controller, or live integration.

## Purpose
The Supreme Agent coordinates specialist agents. It interprets an owner request, creates a bounded plan, selects registered specialists, checks permissions and dependencies, requests approval for sensitive actions, and records outcomes. Specialists work in isolated workspaces.

## Non-negotiable security model
1. Workspace isolation: each agent has a unique workspace. Cross-workspace access is denied unless an explicit, scoped, revocable grant permits a named operation.
2. No implicit credential sharing. Credentials never enter task descriptions, plans, logs, or agent messages. Prefer separately scoped OAuth grants and a secrets vault.
3. Least privilege: check permissions for every action.
4. Approval gates: send, publish, delete, purchase, account changes, and other consequential actions require explicit owner approval. Payments remain disabled in this phase.
5. Auditability: record routing, permission decisions, approvals, outcomes, cancellation, and failures. Never log secrets.
6. No bypass of device locks, MFA, CAPTCHAs, OS permission prompts, provider restrictions, or access controls.
7. Honest status: planned is not executed. Report awaiting approval, running, completed, failed, and cancelled accurately.

## Core flow
1. Receive owner request and assign an ID.
2. Normalize goal, capabilities, and risk.
3. Build a dependency-aware plan using the smallest suitable agent set.
4. Verify each agent is registered, enabled, and capable.
5. Check workspace and action permissions before dispatch.
6. Pause sensitive actions pending owner approval.
7. Dispatch minimum necessary context to the selected agent.
8. Validate structured result identity and store it against the task.
9. Quality-check, retry within policy, or escalate.
10. Return an auditable status and owner-facing summary.

## Initial implementation boundary
The Python package in ultron_core is a deterministic in-process reference kernel. It provides typed contracts, agent registration, workspace authorization, approval gating, and dispatch to explicitly registered adapters. It does not include an LLM planner, persistent database, background worker, Android/Windows control, browser automation, or live integrations.

## Agent contract
Each registration declares a stable agent ID, display name, private workspace ID, capabilities, enabled status, and runtime adapter. Tasks carry an owner request ID, task ID, assigned agent, capability, action, workspace, and minimum input. Credentials must never be included in task payloads.

## Initial action policy
| Action | Initial policy |
|---|---|
| Read/analyze supplied data in own workspace | Allow after capability checks |
| Create/modify own workspace data | Allow after capability checks |
| Access another workspace | Deny unless an explicit read/write grant exists |
| Send, publish, delete, purchase, account changes | Require owner approval |
| Payment / money transfer | Disabled; future support must require per-transaction approval |

## Next milestones
1. Persistent storage, migrations, immutable audit events.
2. Authenticated owner identity and signed, expiring approval tokens.
3. Queue/worker with idempotency, cancellation, timeouts, retries, concurrency limits.
4. LLM planner behind typed schemas and policy validation.
5. Sandboxed agent runtime and skill scanner; imported skills remain staged until reviewed.
6. Permissioned integration registry and secrets-vault adapter.
7. Monitoring, threat modelling, security tests, and deployment hardening.

## Acceptance criteria
- Unregistered, disabled, or under-capable agents cannot receive work.
- Cross-workspace access is denied by default.
- Grants are scoped to source agent, target workspace, operation, and optional expiry.
- Sensitive actions cannot reach an adapter before approval.
- Payments cannot execute in this phase.
- Credentials are absent from task payloads and audit events.
- Results are tied to the task and assigned agent.
- Planning is reported separately from execution.