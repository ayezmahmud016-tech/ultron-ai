import tempfile
import unittest
from pathlib import Path

from ultron_core.workspace import WorkspaceError, WorkspaceHandle, WorkspaceManager
from ultron_core.policy import PolicyError


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.grants = set()
        def authorize(source, target, operation):
            if target == f"agent:{source}" or (source, target, operation) in self.grants:
                return
            raise PolicyError("cross-workspace access denied")
        self.manager = WorkspaceManager(Path(self.temp.name) / "workspaces", authorize)
        self.alpha = WorkspaceHandle(self.manager, "agent-alpha")
        self.beta = WorkspaceHandle(self.manager, "agent-beta")

    def tearDown(self):
        self.temp.cleanup()

    def test_agent_can_read_and_write_only_own_workspace(self):
        self.alpha.write_text("notes/plan.txt", "private alpha")
        self.assertEqual(self.alpha.read_text("notes/plan.txt"), "private alpha")
        self.assertEqual(self.alpha.list_files(), ("notes/plan.txt",))
        with self.assertRaises(PolicyError):
            self.manager.read_other("agent-beta", "agent-alpha", "notes/plan.txt")

    def test_cross_workspace_read_requires_scoped_grant(self):
        self.alpha.write_text("brief.txt", "shared only with grant")
        self.grants.add(("agent-beta", "agent:agent-alpha", "read"))
        self.assertEqual(self.manager.read_other("agent-beta", "agent-alpha", "brief.txt"),
                         "shared only with grant")
        with self.assertRaises(PolicyError):
            self.manager.write_other("agent-beta", "agent-alpha", "brief.txt", "overwrite")

    def test_rejects_path_traversal_and_hidden_paths(self):
        for path in ("../escape.txt", "/etc/passwd", ".env", "folder/../secret"):
            with self.assertRaises(WorkspaceError):
                self.alpha.write_text(path, "nope")

    def test_enforces_file_size_limit(self):
        small = WorkspaceManager(Path(self.temp.name) / "small",
                                 lambda *_: None, max_file_bytes=4)
        handle = WorkspaceHandle(small, "agent-gamma")
        with self.assertRaises(WorkspaceError):
            handle.write_text("large.txt", "12345")

    def test_rejects_symlinked_parent_before_creating_children(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        workspace = Path(self.temp.name) / "workspaces" / "agent-alpha"
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "linked").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(WorkspaceError):
            self.alpha.write_text("linked/should-not-exist.txt", "blocked")
        self.assertFalse((outside / "should-not-exist.txt").exists())

    def test_rejects_symbolic_links(self):
        self.alpha.write_text("safe.txt", "ok")
        link = Path(self.temp.name) / "workspaces" / "agent-alpha" / "link.txt"
        link.symlink_to(Path(self.temp.name) / "outside.txt")
        with self.assertRaises(WorkspaceError):
            self.alpha.read_text("link.txt")


if __name__ == "__main__":
    unittest.main()
