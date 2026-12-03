import tempfile
import unittest
from pathlib import Path

from ultron_core import Action, AgentRegistration, SupremeAgentCore
from ultron_core.persistence import SQLiteStore


class NoopAdapter:
    def run(self, payload):
        return {"success": True, "output": {}}


class QueueHealthTests(unittest.TestCase):
    def test_snapshot_reports_pending_and_lease_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SQLiteStore(Path(directory) / "queue.sqlite3")
            core = SupremeAgentCore(store=store)
            core.register_agent(AgentRegistration(
                agent_id="queueagent", display_name="Queue Agent",
                workspace_id="agent:queueagent", capabilities=frozenset({"work"}),
                adapter=NoopAdapter(),
            ))
            core.create_task(owner_request_id="req-q", agent_id="queueagent",
                capability="work", action=Action.READ, input_data={})
            snapshot = core.queue_health()
            self.assertEqual(snapshot["tasks_by_status"]["planned"], 1)
            self.assertEqual(snapshot["active_leases"], 0)
            self.assertEqual(snapshot["expired_leases"], 0)
            self.assertIsNotNone(snapshot["oldest_pending_age_seconds"])


if __name__ == "__main__":
    unittest.main()
