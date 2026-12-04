import tempfile
from pathlib import Path
import unittest

from ultron_core.container_policy import ContainerLimits, docker_agent_args


class ContainerPolicyTests(unittest.TestCase):
    def test_defaults_are_restrictive(self):
        with tempfile.TemporaryDirectory() as workspace:
            args = docker_agent_args(image="ultron-agent:1.0", workspace_path=workspace)
        self.assertIn("--read-only", args)
        self.assertIn("--cap-drop=ALL", args)
        self.assertIn("--security-opt=no-new-privileges:true", args)
        self.assertIn("--network=none", args)
        self.assertIn("--memory-swap=512m", args)
        self.assertTrue(any(x.startswith("--mount=type=bind") and x.endswith(",rw") for x in args))

    def test_network_requires_explicit_enablement(self):
        with tempfile.TemporaryDirectory() as workspace:
            args = docker_agent_args(
                image="ultron-agent:1.0",
                workspace_path=workspace,
                network_enabled=True,
            )
        self.assertIn("--network=bridge", args)

    def test_limits_are_validated(self):
        with self.assertRaises(ValueError):
            ContainerLimits(memory_mb=32)
        with self.assertRaises(ValueError):
            ContainerLimits(pids_limit=0)

    def test_image_flags_are_rejected(self):
        with tempfile.TemporaryDirectory() as workspace:
            with self.assertRaises(ValueError):
                docker_agent_args(image="--privileged", workspace_path=workspace)

    def test_workspace_must_exist(self):
        with self.assertRaises((ValueError, FileNotFoundError)):
            docker_agent_args(image="ultron-agent:1.0", workspace_path="/path/does/not/exist")


if __name__ == "__main__":
    unittest.main()
