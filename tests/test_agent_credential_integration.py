import tempfile
import unittest
from pathlib import Path
from cryptography.fernet import Fernet
from ultron_core import Action, AgentRegistration, CredentialVault, SupremeAgentCore


class ContextAdapter:
    def __init__(self):
        self.seen_agent_id = None
        self.resolved_secret = None

    def run_with_context(self, payload, context):
        self.seen_agent_id = context.agent_id
        self.resolved_secret = context.credentials.get(
            payload["credential_id"], payload["purpose"])
        return {"success": True, "output": {"connected": True}}


class AgentCredentialIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = CredentialVault(
            str(Path(self.tmp.name) / "vault.sqlite3"), Fernet.generate_key())
        self.core = SupremeAgentCore()
        self.core.configure_credential_vault(self.vault)
        self.adapter = ContextAdapter()
        self.agent = AgentRegistration(
            agent_id="crm-agent", display_name="CRM Agent",
            workspace_id="agent:crm-agent",
            capabilities=frozenset({"crm.read"}), adapter=self.adapter)
        self.core.register_agent(self.agent)

    def tearDown(self):
        self.tmp.cleanup()

    def test_context_resolves_only_exact_agent_grant(self):
        credential = self.vault.store("crm-api", "top-secret-value")
        self.vault.grant(credential["credential_id"], "crm-agent", "crm.read")
        task = self.core.create_task(
            owner_request_id="owner-1", agent_id="crm-agent",
            capability="crm.read", action=Action.READ,
            input_data={"credential_id": credential["credential_id"],
                        "purpose": "crm.read"})
        result = self.core.dispatch(task.task_id)
        self.assertTrue(result.success)
        self.assertEqual(self.adapter.seen_agent_id, "crm-agent")
        self.assertEqual(self.adapter.resolved_secret, "top-secret-value")
        self.assertNotIn("top-secret-value", repr(task.input_data))
        self.assertNotIn("top-secret-value", repr(result.output))

    def test_agent_without_grant_cannot_resolve_secret(self):
        credential = self.vault.store("crm-api", "top-secret-value")
        task = self.core.create_task(
            owner_request_id="owner-2", agent_id="crm-agent",
            capability="crm.read", action=Action.READ,
            input_data={"credential_id": credential["credential_id"],
                        "purpose": "crm.read"})
        result = self.core.dispatch(task.task_id)
        self.assertFalse(result.success)
        self.assertIsNone(self.adapter.resolved_secret)

    def test_context_credentials_are_not_attached_to_legacy_adapter(self):
        class LegacyAdapter:
            def run(self, payload):
                return {"success": True, "output": {"ok": True}}
        legacy = LegacyAdapter()
        self.core.register_agent(AgentRegistration(
            agent_id="legacy-agent", display_name="Legacy",
            workspace_id="agent:legacy-agent",
            capabilities=frozenset({"read"}), adapter=legacy))
        task = self.core.create_task(
            owner_request_id="owner-3", agent_id="legacy-agent",
            capability="read", action=Action.READ, input_data={})
        self.assertTrue(self.core.dispatch(task.task_id).success)


if __name__ == "__main__":
    unittest.main()
