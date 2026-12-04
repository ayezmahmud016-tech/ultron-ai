import tempfile
import unittest
from pathlib import Path

from ultron_core import Action, AgentRegistration, SupremeAgentCore


class WorkspaceAwareAdapter:
    def run(self, payload):
        raise AssertionError("context-aware adapter should receive workspace handle")

    def run_with_context(self, payload, *, workspace):
        workspace.write_text("output/result.txt", payload["text"])
        return {"success": True, "output": {"files": list(workspace.list_files())}}


class WorkspaceDispatchTests(unittest.TestCase):
    def test_dispatch_injects_only_agents_own_workspace_handle(self):
        with tempfile.TemporaryDirectory() as directory:
            core = SupremeAgentCore()
            core.register_agent(AgentRegistration(
                agent_id="writer-agent", display_name="Writer",
                workspace_id="writer-private", capabilities=frozenset({"write"}),
                adapter=WorkspaceAwareAdapter()))
            core.create_workspace_manager(str(Path(directory) / "agent-workspaces"))
            task = core.create_task(owner_request_id="workspace-dispatch",
                agent_id="writer-agent", capability="write", action=Action.READ,
                input_data={"text": "private output"})
            result = core.dispatch(task.task_id)
            self.assertTrue(result.success)
            self.assertEqual(result.output["files"], ["output/result.txt"])


if __name__ == "__main__":
    unittest.main()
