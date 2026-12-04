import os
import tempfile
import unittest
from cryptography.fernet import Fernet
from ultron_core.container_credential_gate import ContainerCredentialDenied, ContainerCredentialGate
from ultron_core.credential_vault import CredentialVault


class ContainerCredentialGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = CredentialVault(os.path.join(self.tmp.name, "vault.sqlite3"), Fernet.generate_key())
        self.credential = self.vault.store("api_token", "do-not-leak")
        self.vault.grant(self.credential["credential_id"], "research-agent", "read_api")
        self.calls = []
        self.gate = ContainerCredentialGate(
            self.vault, agent_id="research-agent", container_id="container-123",
            expected_uid=65532, expected_gid=65532, peer_belongs_to_container=self.verify_peer)

    def verify_peer(self, pid, container_id):
        self.calls.append((pid, container_id))
        return pid == 321 and container_id == "container-123"

    def test_exact_container_identity_and_grant_resolve_secret(self):
        value = self.gate.resolve(peer_pid=321, peer_uid=65532, peer_gid=65532,
            credential_id=self.credential["credential_id"], purpose="read_api")
        self.assertEqual(value, "do-not-leak")
        self.assertEqual(self.calls, [(321, "container-123")])

    def test_wrong_uid_or_gid_is_denied_before_membership_check(self):
        for uid, gid in ((0, 65532), (65532, 0)):
            with self.subTest(uid=uid, gid=gid):
                with self.assertRaises(ContainerCredentialDenied):
                    self.gate.resolve(peer_pid=321, peer_uid=uid, peer_gid=gid,
                        credential_id=self.credential["credential_id"], purpose="read_api")
        self.assertEqual(self.calls, [])

    def test_peer_outside_container_is_denied(self):
        with self.assertRaises(ContainerCredentialDenied):
            self.gate.resolve(peer_pid=999, peer_uid=65532, peer_gid=65532,
                credential_id=self.credential["credential_id"], purpose="read_api")

    def test_missing_membership_verifier_fails_closed(self):
        with self.assertRaises(ValueError):
            ContainerCredentialGate(self.vault, agent_id="research-agent",
                container_id="container-123", expected_uid=65532, expected_gid=65532,
                peer_belongs_to_container=None)

    def test_wrong_agent_scope_is_not_possible_through_gate(self):
        gate = ContainerCredentialGate(self.vault, agent_id="other-agent",
            container_id="container-123", expected_uid=65532, expected_gid=65532,
            peer_belongs_to_container=lambda pid, cid: True)
        with self.assertRaises(ContainerCredentialDenied):
            gate.resolve(peer_pid=321, peer_uid=65532, peer_gid=65532,
                credential_id=self.credential["credential_id"], purpose="read_api")

    def test_revoked_grant_is_denied(self):
        grant = self.vault.list_grants()[0]
        self.vault.revoke_grant(grant["grant_id"])
        with self.assertRaises(ContainerCredentialDenied):
            self.gate.resolve(peer_pid=321, peer_uid=65532, peer_gid=65532,
                credential_id=self.credential["credential_id"], purpose="read_api")


if __name__ == "__main__":
    unittest.main()
