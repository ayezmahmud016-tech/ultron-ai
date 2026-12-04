import os
import socket
import tempfile
import unittest
from pathlib import Path
from cryptography.fernet import Fernet

from ultron_core.container_credential_broker import (
    ContainerCredentialBrokerError, ContainerCredentialClient,
    ContainerUnixCredentialBroker, linux_cgroup_peer_verifier,
)
from ultron_core.credential_vault import CredentialVault


@unittest.skipUnless(os.name == "posix" and hasattr(socket, "SO_PEERCRED"), "Linux SO_PEERCRED required")
class ContainerCredentialBrokerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.vault = CredentialVault(str(self.root / "vault.sqlite3"), Fernet.generate_key())
        self.credential = self.vault.store("token", "container-secret")
        self.vault.grant(self.credential["credential_id"], "research-agent", "read_api")
        self.container_id = "a" * 64
        self.socket_path = self.root / "broker.sock"
        self.broker = ContainerUnixCredentialBroker(
            self.vault, self.socket_path, agent_id="research-agent",
            container_id_provider=lambda: self.container_id,
            peer_belongs_to_container=lambda pid, cid: pid == os.getpid() and cid == self.container_id,
            expected_uid=os.getuid(), expected_gid=os.getgid())
        self.broker.start()
        self.addCleanup(self.broker.close)

    def test_exact_agent_grant_returns_secret_over_socket(self):
        self.assertEqual(ContainerCredentialClient.get(
            self.credential["credential_id"], "read_api", socket_path=str(self.socket_path)),
            "container-secret")

    def test_ungranted_purpose_is_denied(self):
        with self.assertRaises(ContainerCredentialBrokerError):
            ContainerCredentialClient.get(self.credential["credential_id"], "send_money",
                                           socket_path=str(self.socket_path))

    def test_missing_container_identity_denies(self):
        self.container_id = None
        with self.assertRaises(ContainerCredentialBrokerError):
            ContainerCredentialClient.get(self.credential["credential_id"], "read_api",
                                           socket_path=str(self.socket_path))

    def test_wrong_os_identity_denies(self):
        path = self.root / "wrong.sock"
        broker = ContainerUnixCredentialBroker(
            self.vault, path, agent_id="research-agent",
            container_id_provider=lambda: self.container_id,
            peer_belongs_to_container=lambda pid, cid: True,
            expected_uid=os.getuid() + 1, expected_gid=os.getgid())
        broker.start()
        self.addCleanup(broker.close)
        with self.assertRaises(ContainerCredentialBrokerError):
            ContainerCredentialClient.get(self.credential["credential_id"], "read_api",
                                           socket_path=str(path))

    def test_revoked_grant_denies(self):
        grant = self.vault.list_grants()[0]
        self.vault.revoke_grant(grant["grant_id"])
        with self.assertRaises(ContainerCredentialBrokerError):
            ContainerCredentialClient.get(self.credential["credential_id"], "read_api",
                                           socket_path=str(self.socket_path))

    def test_cgroup_verifier_requires_exact_full_id(self):
        proc = self.root / "proc"
        pid_dir = proc / str(os.getpid())
        pid_dir.mkdir(parents=True)
        (pid_dir / "cgroup").write_text(
            "0::/system.slice/docker-" + self.container_id + ".scope\n")
        verify = linux_cgroup_peer_verifier(proc)
        self.assertTrue(verify(os.getpid(), self.container_id))
        self.assertFalse(verify(os.getpid(), self.container_id[:12]))
        self.assertFalse(verify(os.getpid() + 999999, self.container_id))


if __name__ == "__main__":
    unittest.main()
