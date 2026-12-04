import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from ultron_core.persistence import SQLiteStore

class SQLiteStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "ultron.sqlite3"
        self.store = SQLiteStore(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def add_agent(self):
        self.store.register_agent(agent_id="a1", display_name="Research",
            workspace_id="ws-a1", capabilities={"research"}, enabled=True, created_at=1)

    def make_task(self, task_id, status="planned"):
        return SimpleNamespace(task_id=task_id, owner_request_id="r1", agent_id="a1",
            capability="research", action=SimpleNamespace(value="read"), input_data={"q":"demo"},
            workspace_id="ws-a1", status=SimpleNamespace(value=status), approval_id=None)

    def test_task_persists_after_reopen(self):
        self.add_agent()
        self.store.save_task(self.make_task("t1"), created_at=2, updated_at=2)
        reopened = SQLiteStore(self.path)
        self.assertEqual(reopened.get_task_record("t1")["input"], {"q":"demo"})

    def test_pending_task_query(self):
        self.add_agent()
        self.store.save_task(self.make_task("t1", "planned"), created_at=2, updated_at=2)
        self.store.save_task(self.make_task("t2", "running"), created_at=3, updated_at=3)
        self.assertEqual([x["task_id"] for x in self.store.list_pending_tasks()], ["t1"])

    def test_audit_secret_field_rejected(self):
        with self.assertRaises(ValueError):
            self.store.append_audit("bad", 1, {"api_key":"must-not-persist"})

    def test_audit_metadata_persists(self):
        self.store.append_audit("task_created", 10, {"task_id":"t1"})
        self.assertEqual(self.store.list_audit_events()[0]["metadata"]["task_id"], "t1")


    def test_orchestrator_writes_tasks_and_audit_to_store(self):
        from ultron_core import Action, AgentRegistration, SupremeAgentCore

        class Adapter:
            def run(self, payload):
                return {"success": True, "output": {"ok": True}}

        core = SupremeAgentCore(store=self.store)
        core.register_agent(AgentRegistration(
            agent_id="writer", display_name="Writer", workspace_id="ws-writer",
            capabilities=frozenset({"draft"}), adapter=Adapter()))
        task = core.create_task(owner_request_id="request-7", agent_id="writer",
            capability="draft", action=Action.READ, input_data={"brief": "hello"})
        result = core.dispatch(task.task_id)

        self.assertTrue(result.success)
        saved = self.store.get_task_record(task.task_id)
        self.assertEqual(saved["status"], "completed")
        self.assertTrue(any(e["event_type"] == "task_finished"
                            for e in self.store.list_audit_events()))


    def test_pending_task_recovers_after_new_core_instance(self):
        from ultron_core import Action, AgentRegistration, SupremeAgentCore

        class Adapter:
            def run(self, payload):
                return {"success": True, "output": {"resumed": True}}

        first = SupremeAgentCore(store=self.store)
        registration = AgentRegistration(
            agent_id="resume-agent", display_name="Resume Agent",
            workspace_id="ws-resume", capabilities=frozenset({"summarize"}),
            adapter=Adapter())
        first.register_agent(registration)
        original = first.create_task(owner_request_id="restart-test",
            agent_id="resume-agent", capability="summarize",
            action=Action.READ, input_data={"text": "hello"})

        restarted = SupremeAgentCore(store=self.store)
        restarted.register_agent(registration)
        count = restarted.restore_pending_state()
        self.assertEqual(count, 1)
        recovered = restarted.get_task(original.task_id)
        self.assertEqual(recovered.status.value, "planned")
        self.assertTrue(restarted.dispatch(recovered.task_id).success)

    def test_running_task_is_not_replayed_by_pending_recovery(self):
        from ultron_core import Action, AgentRegistration, SupremeAgentCore

        class Adapter:
            def run(self, payload):
                return {"success": True}

        self.store.register_agent(agent_id="crash-agent", display_name="Crash Agent",
            workspace_id="ws-crash", capabilities={"work"}, enabled=True, created_at=1)
        running = self.make_task("interrupted", "running")
        running.agent_id = "crash-agent"
        running.workspace_id = "ws-crash"
        running.capability = "work"
        self.store.save_task(running, created_at=2, updated_at=2)

        restarted = SupremeAgentCore(store=self.store)
        restarted.register_agent(AgentRegistration(
            agent_id="crash-agent", display_name="Crash Agent",
            workspace_id="ws-crash", capabilities=frozenset({"work"}),
            adapter=Adapter()))
        self.assertEqual(restarted.restore_pending_state(), 0)


    def test_signed_approval_is_one_time_and_persisted(self):
        from ultron_core import Action, AgentRegistration, ApprovalTokenSigner, SupremeAgentCore

        class Adapter:
            def run(self, payload):
                return {"success": True, "output": {"sent": True}}

        signer = ApprovalTokenSigner(b"z" * 32)
        core = SupremeAgentCore(store=self.store)
        core.register_agent(AgentRegistration(
            agent_id="approval-agent", display_name="Approval Agent",
            workspace_id="ws-approval", capabilities=frozenset({"notify"}),
            adapter=Adapter()))
        task = core.create_task(owner_request_id="approval-req",
            agent_id="approval-agent", capability="notify",
            action=Action.SEND, input_data={"message": "sample"})
        token = signer.issue(task_id=task.task_id, approval_id=task.approval_id,
            approved=True, subject="authenticated-owner")
        core.record_approval_token(token, signer)
        with self.assertRaises(ValueError):
            core.record_approval_token(token, signer)
        self.assertTrue(core.dispatch(task.task_id).success)


    def test_task_claim_is_atomic_and_exposes_expired_lease(self):
        self.add_agent()
        self.store.save_task(self.make_task("lease-task"), created_at=10, updated_at=10)
        self.assertTrue(self.store.claim_task("lease-task", "worker-a",
            lease_seconds=30, now_epoch=100))
        self.assertFalse(self.store.claim_task("lease-task", "worker-b",
            lease_seconds=30, now_epoch=101))
        expired = self.store.list_expired_task_leases(now_epoch=130)
        self.assertEqual(expired[0]["worker_id"], "worker-a")
        self.assertTrue(self.store.release_task_lease("lease-task", "worker-a"))
        self.assertFalse(self.store.release_task_lease("lease-task", "worker-a"))

    def test_workspace_grant_can_be_revoked_from_persistence(self):
        from ultron_core import WorkspaceGrant
        self.add_agent()
        self.store.register_agent(agent_id="a2", display_name="Writer",
            workspace_id="ws-a2", capabilities={"write"}, enabled=True, created_at=1)
        grant = WorkspaceGrant("grant-persist", "a1", "ws-a2", frozenset({"read"}))
        self.store.save_grant(grant, created_at=2)
        self.assertEqual(self.store.list_workspace_grants()[0]["grant_id"], "grant-persist")
        self.assertTrue(self.store.revoke_workspace_grant("grant-persist"))
        self.assertFalse(self.store.revoke_workspace_grant("grant-persist"))
        self.assertEqual(self.store.list_workspace_grants(), [])

    def test_completed_dispatch_releases_worker_lease(self):
        from ultron_core import Action, AgentRegistration, SupremeAgentCore

        class Adapter:
            def run(self, payload):
                return {"success": True, "output": {"ok": True}}

        core = SupremeAgentCore(store=self.store)
        core.register_agent(AgentRegistration(
            agent_id="lease-agent", display_name="Lease Agent",
            workspace_id="ws-lease", capabilities=frozenset({"run"}),
            adapter=Adapter()))
        task = core.create_task(owner_request_id="lease-request",
            agent_id="lease-agent", capability="run", action=Action.READ,
            input_data={})
        self.assertTrue(core.dispatch(task.task_id).success)
        self.assertEqual(self.store.list_expired_task_leases(now_epoch=9999999999), [])
        self.assertFalse(self.store.claim_task(task.task_id, "late-worker",
            now_epoch=9999999999))

if __name__ == "__main__":
    unittest.main()
