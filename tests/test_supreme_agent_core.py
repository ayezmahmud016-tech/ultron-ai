import unittest
from ultron_core import Action, AgentRegistration, Approval, SupremeAgentCore, TaskStatus, WorkspaceGrant
from ultron_core.policy import PolicyError

class EchoAdapter:
    def run(self, payload):
        return {"success": True, "output": {"received": payload}}

class SupremeAgentCoreTests(unittest.TestCase):
    def setUp(self):
        self.core = SupremeAgentCore()
        self.core.register_agent(AgentRegistration(
            agent_id="research", display_name="Research Agent",
            workspace_id="ws-research", capabilities=frozenset({"research"}),
            adapter=EchoAdapter(),
        ))

    def test_normal_task_dispatches(self):
        task = self.core.create_task(owner_request_id="req-1", agent_id="research",
            capability="research", action=Action.READ, input_data={"topic": "test"})
        result = self.core.dispatch(task.task_id)
        self.assertTrue(result.success)
        self.assertEqual(self.core.get_task(task.task_id).status, TaskStatus.COMPLETED)

    def test_sensitive_action_waits_for_approval(self):
        task = self.core.create_task(owner_request_id="req-2", agent_id="research",
            capability="research", action=Action.SEND, input_data={"message": "hello"})
        self.assertEqual(task.status, TaskStatus.AWAITING_APPROVAL)
        with self.assertRaises(PolicyError):
            self.core.dispatch(task.task_id)
        self.core.record_approval(Approval(task.approval_id, task.task_id, True, "owner"))
        self.assertTrue(self.core.dispatch(task.task_id).success)

    def test_payment_is_disabled(self):
        with self.assertRaises(PolicyError):
            self.core.create_task(owner_request_id="req-3", agent_id="research",
                capability="research", action=Action.PAYMENT, input_data={"amount": 10})

    def test_cross_workspace_denied_then_scoped_grant_allowed(self):
        with self.assertRaises(PolicyError):
            self.core.authorize_workspace_access("research", "ws-finance", "read")
        self.core.add_workspace_grant(WorkspaceGrant("g-1", "research", "ws-finance",
                                                     frozenset({"read"})))
        self.core.authorize_workspace_access("research", "ws-finance", "read")
        with self.assertRaises(PolicyError):
            self.core.authorize_workspace_access("research", "ws-finance", "write")

    def test_workspace_grant_can_be_listed_and_revoked(self):
        grant = WorkspaceGrant("grant-revoke", "research", "ws-finance",
                               frozenset({"read"}))
        self.core.add_workspace_grant(grant)
        self.assertEqual(self.core.list_workspace_grants()[0]["grant_id"], "grant-revoke")
        self.assertTrue(self.core.revoke_workspace_grant("grant-revoke"))
        self.assertFalse(self.core.revoke_workspace_grant("grant-revoke"))
        with self.assertRaises(PolicyError):
            self.core.authorize_workspace_access("research", "ws-finance", "read")

    def test_disabled_agent_cannot_access_workspace(self):
        self.core.register_agent(AgentRegistration(
            agent_id="disabled", display_name="Disabled Agent",
            workspace_id="ws-disabled", capabilities=frozenset({"research"}),
            adapter=EchoAdapter(), enabled=False))
        with self.assertRaises(PolicyError):
            self.core.authorize_workspace_access("disabled", "ws-disabled", "read")

    def test_missing_capability_is_rejected(self):
        with self.assertRaises(PolicyError):
            self.core.create_task(owner_request_id="req-4", agent_id="research",
                capability="payments", action=Action.READ, input_data={})

if __name__ == "__main__":
    unittest.main()
