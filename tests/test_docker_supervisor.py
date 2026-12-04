import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from cryptography.fernet import Fernet
from ultron_core.credential_vault import CredentialVault
from ultron_core.container_preflight import ContainerPreflightError

from ultron_core.container_policy import ContainerLimits
from ultron_core.docker_supervisor import ContainerExecutionError, DockerExecutionSupervisor


class DockerSupervisorTests(unittest.TestCase):
    def setUp(self):
        if os.name != "posix":
            self.skipTest("Fake executable test requires POSIX")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.workspace_root = self.root / "workspaces"
        self.workspace_root.mkdir()
        self.workspace = self.workspace_root / "agent-a"
        self.workspace.mkdir()
        self.docker = self.root / "fake-docker"
        self.docker.write_text(textwrap.dedent("""\
            #!/usr/bin/env python3
            import json, pathlib, sys, time
            args = sys.argv[1:]
            if args and args[0] == "info":
                print(json.dumps({"CgroupDriver": "systemd", "CgroupVersion": "2",
                                  "SecurityOptions": ["name=seccomp", "name=cgroupns"]}))
                sys.exit(0)
            input_data = sys.stdin.buffer.read()
            json.loads(input_data)
            assert input_data.endswith(bytes([10]))
            if args and args[0] in ("kill", "rm"):
                sys.exit(0)
            cidfile = pathlib.Path(args[args.index("--cidfile") + 1])
            cidfile.write_text("a" * 64)
            if "slow-agent" in args:
                time.sleep(5)
            if "large-agent" in args:
                sys.stdout.write("x" * 100000)
                sys.exit(0)
            if any("credentials.sock" in arg for arg in args):
                sys.stdout.write(json.dumps({"credential_socket_mounted": True}))
                sys.exit(0)
            sys.stdout.write(json.dumps({"success": True, "output": {"ok": True}}))
            """), encoding="utf-8")
        self.docker.chmod(0o700)

    def make_runner(self, timeout=3):
        return DockerExecutionSupervisor(
            image="registry.example/agent@sha256:" + "a" * 64,
            command=("agent-entrypoint",), workspace_root=self.workspace_root,
            docker_executable=str(self.docker),
            limits=ContainerLimits(timeout_seconds=timeout))

    def test_runs_fixed_digest_pinned_container(self):
        result = self.make_runner().run(
            agent_id="research-agent", workspace_path=self.workspace,
            payload={"query": "safe"})
        self.assertEqual(result, {"success": True, "output": {"ok": True}})

    def test_optional_vault_mounts_per_execution_credential_socket(self):
        vault = CredentialVault(str(self.root / "vault.sqlite3"), Fernet.generate_key())
        runner = DockerExecutionSupervisor(
            image="registry.example/agent@sha256:" + "a" * 64,
            command=("agent-entrypoint",), workspace_root=self.workspace_root,
            docker_executable=str(self.docker), credential_vault=vault,
            limits=ContainerLimits(timeout_seconds=3))
        result = runner.run(agent_id="research-agent", workspace_path=self.workspace,
                            payload={"query": "safe"})
        self.assertEqual(result, {"credential_socket_mounted": True})

    def test_vault_requires_successful_host_preflight(self):
        vault = CredentialVault(str(self.root / "preflight-vault.sqlite3"), Fernet.generate_key())
        def failed_preflight(*args, **kwargs):
            return type("Result", (), {"returncode": 1, "stdout": "", "stderr": ""})()
        runner = DockerExecutionSupervisor(
            image="registry.example/agent@sha256:" + "a" * 64,
            command=("agent-entrypoint",), workspace_root=self.workspace_root,
            docker_executable=str(self.docker), credential_vault=vault,
            credential_preflight_runner=failed_preflight)
        with self.assertRaises(ContainerPreflightError):
            runner.run(agent_id="research-agent", workspace_path=self.workspace,
                       payload={"query": "safe"})

    def test_rejects_mutable_image_tag(self):
        with self.assertRaises(ValueError):
            DockerExecutionSupervisor(
                image="registry.example/agent:latest", command=("agent",),
                workspace_root=self.workspace_root)

    def test_rejects_workspace_escape(self):
        outside = self.root / "outside"
        outside.mkdir()
        with self.assertRaises(ValueError):
            self.make_runner().run(agent_id="agent-a", workspace_path=outside, payload={})

    def test_hard_timeout_stops_container(self):
        runner = DockerExecutionSupervisor(
            image="registry.example/agent@sha256:" + "b" * 64,
            command=("slow-agent",), workspace_root=self.workspace_root,
            docker_executable=str(self.docker),
            limits=ContainerLimits(timeout_seconds=1))
        with self.assertRaises(ContainerExecutionError):
            runner.run(agent_id="agent-a", workspace_path=self.workspace, payload={})


    def test_result_output_is_hard_bounded_while_streaming(self):
        runner = DockerExecutionSupervisor(
            image="registry.example/agent@sha256:" + "d" * 64,
            command=("large-agent",), workspace_root=self.workspace_root,
            docker_executable=str(self.docker), max_result_bytes=32)
        with self.assertRaisesRegex(ContainerExecutionError, "size limit"):
            runner.run(agent_id="agent-a", workspace_path=self.workspace, payload={})

    def test_payload_size_is_bounded(self):
        runner = DockerExecutionSupervisor(
            image="registry.example/agent@sha256:" + "c" * 64,
            command=("agent",), workspace_root=self.workspace_root,
            docker_executable=str(self.docker), max_payload_bytes=4)
        with self.assertRaises(ContainerExecutionError):
            runner.run(agent_id="agent-a", workspace_path=self.workspace,
                       payload={"value": "too long"})


if __name__ == "__main__":
    unittest.main()
