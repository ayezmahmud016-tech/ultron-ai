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

if __name__ == "__main__":
    unittest.main()
