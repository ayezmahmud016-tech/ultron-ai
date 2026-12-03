"""Read-only registry for imported ULTRON instruction skills.

Skill files are guidance text, not executable agents. This module validates
manifest entries and file boundaries; it never imports or executes skill code.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_NAME = re.compile(r"^[a-z][a-z0-9-]{1,63}$")


class SkillRegistryError(ValueError):
    pass


@dataclass(frozen=True)
class SkillEntry:
    name: str
    path: str
    source_url: str
    status: str
    scripts_executed: bool
    description: str


class SkillRegistry:
    def __init__(self, repository_root: str | Path, manifest_path: str | Path) -> None:
        self.root = Path(repository_root).resolve()
        manifest = Path(manifest_path)
        if not manifest.is_absolute():
            manifest = self.root / manifest
        self.manifest_path = manifest.resolve()
        if self.root not in self.manifest_path.parents:
            raise SkillRegistryError("Manifest must be inside the repository root")
        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SkillRegistryError("Skill manifest could not be read") from exc
        if raw.get("schema_version") != 1 or not isinstance(raw.get("skills"), list):
            raise SkillRegistryError("Unsupported skill manifest schema")
        entries = {}
        for item in raw["skills"]:
            entry = self._validate_entry(item)
            if entry.name in entries:
                raise SkillRegistryError(f"Duplicate skill name: {entry.name}")
            entries[entry.name] = entry
        self._entries = entries

    def list_skills(self) -> tuple[SkillEntry, ...]:
        return tuple(self._entries[name] for name in sorted(self._entries))

    def get_skill(self, name: str) -> SkillEntry:
        try:
            return self._entries[name]
        except KeyError as exc:
            raise SkillRegistryError(f"Unknown skill: {name}") from exc

    def review_summary(self) -> dict[str, Any]:
        entries = self.list_skills()
        return {
            "total": len(entries),
            "staged_review_required": sum(
                entry.status == "staged-review-required" for entry in entries
            ),
            "scripts_executed": sum(entry.scripts_executed for entry in entries),
            "activation_enabled": False,
            "note": "Instruction files only; no skill code is activated or executed.",
        }

    def _validate_entry(self, item: Any) -> SkillEntry:
        if not isinstance(item, dict):
            raise SkillRegistryError("Each skill manifest entry must be an object")
        name = item.get("name")
        relative = item.get("path")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise SkillRegistryError("Skill name is invalid")
        if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
            raise SkillRegistryError(f"Skill {name} must use a repository-relative path")
        candidate = (self.root / relative).resolve()
        if self.root not in candidate.parents or candidate.name != "SKILL.md":
            raise SkillRegistryError(f"Skill {name} path escapes the skills directory")
        if not candidate.is_file():
            raise SkillRegistryError(f"Skill file is missing: {name}")
        if item.get("status") not in {"staged-review-required", "reviewed-approved", "rejected"}:
            raise SkillRegistryError(f"Skill {name} has an unknown review status")
        if item.get("scripts_executed") is not False:
            raise SkillRegistryError(f"Imported skill {name} must not execute scripts")
        source_url = item.get("source_url", "")
        if not isinstance(source_url, str) or not source_url.startswith("https://"):
            raise SkillRegistryError(f"Skill {name} source URL must use HTTPS")
        content = candidate.read_text(encoding="utf-8")
        frontmatter = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
        if frontmatter is None:
            raise SkillRegistryError(f"Skill {name} has no valid YAML frontmatter")
        name_match = re.search(r"^name:\s*([a-z0-9-]+)\s*$", frontmatter.group(1), re.MULTILINE)
        description_match = re.search(r"^description:\s*(.+)$", frontmatter.group(1), re.MULTILINE)
        if name_match is None or name_match.group(1) != name:
            raise SkillRegistryError(f"Skill {name} frontmatter name does not match manifest")
        if description_match is None or not description_match.group(1).strip():
            raise SkillRegistryError(f"Skill {name} needs a non-empty description")
        return SkillEntry(
            name=name,
            path=relative,
            source_url=source_url,
            status=item["status"],
            scripts_executed=False,
            description=description_match.group(1).strip(),
        )
