import unittest

from ultron_core.process_isolation import (
    ProcessExecutionError,
    ProcessIsolatedAdapter,
)


FACTORIES = {
    "echo": "tests.process_fixture:EchoAdapter",
    "slow": "tests.process_fixture:SlowAdapter",
}


class ProcessIsolationTests(unittest.TestCase):
    def test_json_payload_and_result_cross_process_boundary(self):
        adapter = ProcessIsolatedAdapter("echo", allowed_factories=FACTORIES)
        result = adapter.run({"message": "hello"})
        self.assertTrue(result["success"])
        self.assertEqual(result["output"]["echo"], {"message": "hello"})

    def test_worker_is_terminated_on_timeout(self):
        adapter = ProcessIsolatedAdapter(
            "slow", allowed_factories=FACTORIES, timeout_seconds=0.2
        )
        with self.assertRaisesRegex(ProcessExecutionError, "timed out"):
            adapter.run({"seconds": 5})

    def test_unknown_adapter_key_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "allowlist"):
            ProcessIsolatedAdapter("untrusted", allowed_factories=FACTORIES)

    def test_non_json_payload_is_rejected(self):
        adapter = ProcessIsolatedAdapter("echo", allowed_factories=FACTORIES)
        with self.assertRaisesRegex(ProcessExecutionError, "JSON serializable"):
            adapter.run({"bad": object()})

    def test_payload_size_is_bounded(self):
        adapter = ProcessIsolatedAdapter(
            "echo", allowed_factories=FACTORIES, max_payload_bytes=8
        )
        with self.assertRaisesRegex(ProcessExecutionError, "size limit"):
            adapter.run({"message": "far too large"})


if __name__ == "__main__":
    unittest.main()
