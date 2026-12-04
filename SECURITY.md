# ULTRON Skill Security Policy

## Import policy
1. Record repository URL, source path, commit SHA, license, and import date.
2. Read all instruction files before activation.
3. Enumerate every script, binary, dependency, network endpoint, and requested permission.
4. Do not run imported code during review.
5. Test only in a disposable sandbox with no production credentials, no host mounts, and restricted network access.
6. Reject obfuscated code, credential harvesting, stealth/persistence, privilege escalation, exfiltration, or instructions that override owner permissions.
7. Pin versions and hashes; review updates as new imports.

## Runtime policy
- Skills are guidance, not authority. The permission manager remains authoritative.
- Apply least privilege per agent and per task.
- Never share one agent's private workspace, queue, memory, or credentials with another agent unless the owner grants a scoped exception.
- Require explicit approval for sending messages, publishing, purchases, payments, deleting data, or changing access controls.
- Log skill activation, tool calls, approvals, failures, and outputs.
- Provide a kill switch and revocation mechanism.

## Current status
Imported packages are staged for review. They are not yet executable or activated in a production ULTRON runtime.

## Workspace isolation
- Give each agent a distinct workspace directory and a capability-limited workspace handle.
- Cross-agent access is denied by default and requires an expiring, operation-scoped grant.
- Reject path traversal, symbolic links, hidden/system paths, and oversized files.
- Keep the workspace root private to the ULTRON service account; never expose it as a static web directory.
- Application-level path checks do not replace OS/container isolation. Untrusted adapters must run in restricted processes/containers with no host or secret-store mounts.
