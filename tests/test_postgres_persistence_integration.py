import os
import unittest
from types import SimpleNamespace
from uuid import uuid4

from ultron_core.postgres_persistence import PostgresStore


@unittest.skipUnless(os.environ.get("ULTRON_TEST_DATABASE_URL"), "PostgreSQL integration URL not configured")
class PostgresStoreIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.owner_id = "ultron-test-" + uuid4().hex
        cls.store = PostgresStore(os.environ["ULTRON_TEST_DATABASE_URL"], cls.owner_id)

    @classmethod
    def tearDownClass(cls):
        import psycopg
        with psycopg.connect(os.environ["ULTRON_TEST_DATABASE_URL"], sslmode="require") as db:
            db.execute("delete from ultron.owners where owner_id=%s", (cls.owner_id,))

    def test_agent_task_lease_result_nonce_and_audit_round_trip(self):
        agent_id = "agent-" + uuid4().hex
        workspace_id = "workspace-" + uuid4().hex
        task_id = "task-" + uuid4().hex
        self.store.register_agent(agent_id=agent_id, display_name="Integration Agent",
                                  workspace_id=workspace_id, capabilities={"read"},
                                  enabled=True, created_at=100)
        task = SimpleNamespace(
            task_id=task_id, owner_request_id="integration-request", agent_id=agent_id,
            capability="read", action=SimpleNamespace(value="read"),
            input_data={"message": "hello"}, workspace_id=workspace_id,
            status=SimpleNamespace(value="planned"), approval_id=None,
        )
        self.store.save_task(task, created_at=100, updated_at=100)
        self.assertEqual(self.store.get_task_record(task_id)["input"], {"message": "hello"})
        self.assertTrue(self.store.claim_task(task_id, "integration-worker", now_epoch=200))
        self.assertFalse(self.store.claim_task(task_id, "second-worker", now_epoch=201))
        self.assertTrue(self.store.release_task_lease(task_id, "integration-worker"))
        self.assertTrue(self.store.consume_approval_nonce("one-time-nonce", task_id, 202))
        self.assertFalse(self.store.consume_approval_nonce("one-time-nonce", task_id, 203))
        result = SimpleNamespace(task_id=task_id, agent_id=agent_id, success=True,
                                 output={"ok": True}, error=None)
        self.store.save_result(result, created_at=204)
        self.store.append_audit("integration_test", 205, {"task_id": task_id})
        self.assertTrue(any(item["event_type"] == "integration_test"
                            for item in self.store.list_audit_events()))


if __name__ == "__main__":
    unittest.main()
