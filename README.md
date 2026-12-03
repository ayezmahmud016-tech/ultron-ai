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
