import tempfile
import unittest
from pathlib import Path

from ultron_core import Action, AgentBlueprint, AgentFactory, DockerAgentAdapter, SupremeAgentCore


class FakeContainerSupervisor:
    def __init__(self):
        self.calls = []

    def run(self, *, agent_id, workspace_path, payload):
        self.calls.append((agent_id, Path(workspace_path), dict(payload)))
        return {"success": True, "output": {"container_agent": agent_id, "received": dict(payload)}}


class ContainerAgentIntegrationTests(unittest.TestCase):
    def test_registered_container_adapter_receives_only_bound_identity_and_task(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "research-agent").mkdir()
            supervisor = FakeContainerSupervisor()
            adapter = DockerAgentAdapter("research-agent", supervisor, workspace_root=root)
            core = SupremeAgentCore()
            factory = AgentFactory(
                core,
                trusted_adapters={"research-container": adapter},
                adapter_capabilities={"research-container": frozenset({"research"})},
            )
            factory.create(AgentBlueprint(
                agent_id="research-agent", display_name="Research Agent",
                adapter_key="research-container", capabilities=frozenset({"research"}),
            ))
            task = core.create_task(
                owner_request_id="owner-request", agent_id="research-agent",
                capability="research", action=Action.READ,
                input_data={"topic": "container runtime"},
            )
            result = core.dispatch(task.task_id)
            self.assertTrue(result.success)
            self.assertEqual(result.output["container_agent"], "research-agent")
            self.assertEqual(supervisor.calls[0][0], "research-agent")
            self.assertEqual(supervisor.calls[0][1], root / "research-agent")
            self.assertEqual(supervisor.calls[0][2], {"topic": "container runtime"})

    def test_task_payload_cannot_override_container_identity_or_workspace(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            adapter = DockerAgentAdapter("agent-alpha", FakeContainerSupervisor(),
                                         workspace_root=root)
            result = adapter.run({"agent_id": "agent-beta",
                                  "workspace_path": "/etc",
                                  "payload": {"override": True}})
            self.assertTrue(result["success"])
            self.assertEqual(result["output"]["container_agent"], "agent-alpha")


    def test_factory_rejects_registration_under_different_agent_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            adapter = DockerAgentAdapter("agent-alpha", FakeContainerSupervisor(),
                                         workspace_root=root)
            core = SupremeAgentCore()
            factory = AgentFactory(
                core, trusted_adapters={"container": adapter},
                adapter_capabilities={"container": frozenset({"research"})})
            with self.assertRaisesRegex(PermissionError, "different agent identity"):
                factory.create(AgentBlueprint(
                    agent_id="agent-bravo", display_name="Bravo",
                    adapter_key="container", capabilities=frozenset({"research"})))

    def test_rejects_workspace_outside_agent_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            outside = root / "elsewhere"
            outside.mkdir()
            with self.assertRaises(ValueError):
                DockerAgentAdapter("agent-alpha", FakeContainerSupervisor(),
                                   workspace_root=root, workspace_path=outside)


if __name__ == "__main__":
    unittest.main()
