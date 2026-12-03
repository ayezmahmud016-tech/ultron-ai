import tempfile
import unittest
from pathlib import Path

from ultron_core.skill_registry import SkillRegistry, SkillRegistryError


class SkillRegistryTests(unittest.TestCase):
    def test_repository_manifest_loads_staged_instruction_skills(self):
        root = Path(__file__).resolve().parents[1]
        registry = SkillRegistry(root, "skills/manifest.json")
        summary = registry.review_summary()
        self.assertEqual(summary["total"], 7)
        self.assertEqual(summary["staged_review_required"], 7)
        self.assertFalse(summary["activation_enabled"])
        self.assertEqual(summary["scripts_executed"], 0)
        self.assertEqual(registry.get_skill("xlsx").name, "xlsx")

    def test_rejects_path_traversal_and_missing_skill(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "skills").mkdir()
            manifest = root / "skills" / "manifest.json"
            manifest.write_text(
                '{"schema_version":1,"skills":[{"name":"bad-skill",'
                '"path":"../outside/SKILL.md","source_url":"https://example.com",'
                '"status":"staged-review-required","scripts_executed":false}]}',
                encoding="utf-8",
            )
            with self.assertRaises(SkillRegistryError):
                SkillRegistry(root, manifest)


if __name__ == "__main__":
    unittest.main()
