import unittest
from ultron_core import AgentBlueprint, AgentFactory, SupremeAgentCore

class StubAdapter:
    def run(self, payload):
        return {"success": True, "output": payload}

class AgentFactoryTests(unittest.TestCase):
    def setUp(self):
        self.core = SupremeAgentCore()
        self.adapter = StubAdapter()
        self.factory = AgentFactory(self.core,
            trusted_adapters={"text": self.adapter},
            adapter_capabilities={"text": frozenset({"summarize", "draft"})})

    def test_creates_agent_with_private_workspace(self):
        agent = self.factory.create(AgentBlueprint(
            agent_id="writer-01", display_name="Writer", adapter_key="text",
            capabilities=frozenset({"draft"})))
        self.assertEqual(agent.workspace_id, "agent:writer-01")
        self.assertEqual(agent.capabilities, frozenset({"draft"}))

    def test_rejects_capability_escalation(self):
        with self.assertRaises(PermissionError):
            self.factory.create(AgentBlueprint(
                agent_id="writer-02", display_name="Writer", adapter_key="text",
                capabilities=frozenset({"payments"})))

    def test_rejects_untrusted_adapter(self):
        with self.assertRaises(PermissionError):
            self.factory.create(AgentBlueprint(
                agent_id="writer-03", display_name="Writer", adapter_key="shell",
                capabilities=frozenset({"draft"})))

    def test_rejects_invalid_agent_id(self):
        with self.assertRaises(ValueError):
            self.factory.create(AgentBlueprint(
                agent_id="Bad ID", display_name="Writer", adapter_key="text",
                capabilities=frozenset({"draft"})))

if __name__ == "__main__":
    unittest.main()
