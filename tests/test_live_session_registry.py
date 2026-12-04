import os
import tempfile
import unittest
from pathlib import Path

from ultron_core.live_session_registry import LiveSessionRegistry, LiveSessionRegistryError


class LiveSessionRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "live.sqlite3"
        self.registry = LiveSessionRegistry(self.path)

    def test_owner_can_register_list_and_end_session(self):
        self.registry.register("owner-a", "live_123")
        self.assertTrue(self.registry.is_active_owner("owner-a", "live_123"))
        self.assertEqual(self.registry.list_active("owner-a")[0]["session_id"], "live_123")
        self.assertTrue(self.registry.mark_ended("owner-a", "live_123"))
        self.assertFalse(self.registry.is_active_owner("owner-a", "live_123"))
        self.assertEqual(self.registry.list_active("owner-a"), ())

    def test_other_owner_cannot_inspect_or_end_session(self):
        self.registry.register("owner-a", "live_123")
        self.assertFalse(self.registry.is_active_owner("owner-b", "live_123"))
        self.assertFalse(self.registry.mark_ended("owner-b", "live_123"))
        self.assertTrue(self.registry.is_active_owner("owner-a", "live_123"))

    def test_duplicate_session_id_is_rejected(self):
        self.registry.register("owner-a", "live_123")
        with self.assertRaises(LiveSessionRegistryError):
            self.registry.register("owner-b", "live_123")

    def test_database_file_is_private(self):
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
