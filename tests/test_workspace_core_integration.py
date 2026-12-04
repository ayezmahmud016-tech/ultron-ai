import tempfile
import unittest
from pathlib import Path

from ultron_core import Action, AgentRegistration, SupremeAgentCore
from ultron_core.policy import PolicyError
from ultron_core.workspace import WorkspaceHandle


class EchoAdapter:
    def run(self, payload):
        return {"success": True, "output": payload}


class WorkspaceCoreIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.core = SupremeAgentCore()
        self.core.register_agent(AgentRegistration(
            agent_id="agent-alpha", display_name="Alpha",
            workspace_id="custom-alpha-ws", capabilities=frozenset({"read"}),
            adapter=EchoAdapter()))
        self.core.register_agent(AgentRegistration(
            agent_id="agent-beta", display_name="Beta",
            workspace_id="custom-beta-ws", capabilities=frozenset({"read"}),
            adapter=EchoAdapter()))
        self.manager = self.core.create_workspace_manager(
            str(Path(self.temp.name) / "workspaces"))

    def tearDown(self):
        self.temp.cleanup()

    def test_core_policy_enforces_private_workspace_and_scoped_grant(self):
        alpha = WorkspaceHandle(self.manager, "agent-alpha")
        alpha.write_text("private.txt", "alpha data")
        self.assertEqual(alpha.list_files(), ("private.txt",))
        with self.assertRaises(PolicyError):
            self.manager.read_other("agent-beta", "agent-alpha", "private.txt")
        from ultron_core import WorkspaceGrant
        self.core.add_workspace_grant(WorkspaceGrant(
            "grant-alpha-read", "agent-beta", "custom-alpha-ws", frozenset({"read"})))
        self.assertEqual(
            self.manager.read_other("agent-beta", "agent-alpha", "private.txt"),
            "alpha data")


if __name__ == "__main__":
    unittest.main()
