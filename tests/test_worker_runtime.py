import tempfile
import time
import unittest
from pathlib import Path

from ultron_core import Action, AgentRegistration, SupremeAgentCore
from ultron_core.persistence import SQLiteStore
from ultron_core.runtime import WorkerSupervisor


class SlowEchoAdapter:
    def run(self, payload):
        time.sleep(payload.get("delay", 0.01))
        return {"success": True, "output": {"ok": True}}


class WorkerSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = SQLiteStore(Path(self.temp.name) / "runtime.sqlite3")
        self.core = SupremeAgentCore(store=self.store)
        self.core.register_agent(AgentRegistration(
            agent_id="worker", display_name="Worker",
            workspace_id="agent:worker", capabilities=frozenset({"work"}),
            adapter=SlowEchoAdapter(),
        ))

    def tearDown(self):
        self.temp.cleanup()

    def test_worker_executes_ready_tasks_with_bounded_pool(self):
        tasks = [
            self.core.create_task(owner_request_id=f"req-{i}", agent_id="worker",
                capability="work", action=Action.READ,
                input_data={"delay": 0.02})
            for i in range(5)
        ]
        supervisor = WorkerSupervisor(self.core, max_workers=2,
                                       poll_interval_seconds=0.1)
        supervisor.start()
        deadline = time.monotonic() + 5
        try:
            while time.monotonic() < deadline:
                tasks_finished = all(
                    self.core.get_task(task.task_id).status.value == "completed"
                    for task in tasks
                )
                if tasks_finished and supervisor.health()["completed"] == len(tasks):
                    break
                time.sleep(0.02)
        finally:
            supervisor.stop()
        self.assertTrue(all(self.core.get_task(task.task_id).status.value == "completed"
                            for task in tasks))
        health = supervisor.health()
        self.assertLessEqual(health["max_workers"], 2)
        self.assertEqual(health["completed"], 5)

    def test_requires_persistent_core(self):
        with self.assertRaises(ValueError):
            WorkerSupervisor(SupremeAgentCore())


if __name__ == "__main__":
    unittest.main()
