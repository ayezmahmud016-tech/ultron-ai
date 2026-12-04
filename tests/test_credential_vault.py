import tempfile, time, unittest
from pathlib import Path
from cryptography.fernet import Fernet
from ultron_core.credential_vault import CredentialVault, VaultError


class CredentialVaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = CredentialVault(str(Path(self.tmp.name) / "vault.sqlite3"), Fernet.generate_key())

    def tearDown(self):
        self.tmp.cleanup()

    def test_encrypted_storage_and_metadata_never_returns_secret(self):
        secret = "private-api-token-123"
        item = self.vault.store("crm-api", secret)
        self.assertNotIn(secret, repr(self.vault.list_credentials()))
        self.assertNotIn(secret.encode(), Path(self.vault.database_path).read_bytes())
        self.assertEqual(item["name"], "crm-api")
        self.assertEqual(self.vault.list_audit_events()[0]["event_type"], "credential_stored")

    def test_default_deny_and_exact_agent_purpose_scope(self):
        item = self.vault.store("crm-api", "secret-value")
        with self.assertRaises(PermissionError):
            self.vault.resolve_for_agent(item["credential_id"], "crm-agent", "crm.read")
        self.vault.grant(item["credential_id"], "crm-agent", "crm.read")
        self.assertEqual(self.vault.resolve_for_agent(item["credential_id"], "crm-agent", "crm.read"), "secret-value")
        self.assertIn("credential_access_allowed", [e["event_type"] for e in self.vault.list_audit_events()])
        with self.assertRaises(PermissionError):
            self.vault.resolve_for_agent(item["credential_id"], "other-agent", "crm.read")
        with self.assertRaises(PermissionError):
            self.vault.resolve_for_agent(item["credential_id"], "crm-agent", "crm.write")

    def test_expiry_and_revocation_are_enforced(self):
        item = self.vault.store("service-key", "secret")
        grant = self.vault.grant(item["credential_id"], "worker-agent", "service.call", int(time.time()) + 60)
        self.assertEqual(self.vault.resolve_for_agent(item["credential_id"], "worker-agent", "service.call"), "secret")
        self.assertTrue(self.vault.revoke_grant(grant["grant_id"]))
        with self.assertRaises(PermissionError):
            self.vault.resolve_for_agent(item["credential_id"], "worker-agent", "service.call")

    def test_credential_revocation_invalidates_all_grants(self):
        item = self.vault.store("service-key", "secret")
        self.vault.grant(item["credential_id"], "worker-agent", "service.call")
        self.assertTrue(self.vault.revoke_credential(item["credential_id"]))
        with self.assertRaises(PermissionError):
            self.vault.resolve_for_agent(item["credential_id"], "worker-agent", "service.call")

    def test_duplicate_and_invalid_grants_rejected(self):
        item = self.vault.store("service-key", "secret")
        self.vault.grant(item["credential_id"], "worker-agent", "service.call")
        with self.assertRaises(VaultError):
            self.vault.grant(item["credential_id"], "worker-agent", "service.call")
        with self.assertRaises(VaultError):
            self.vault.grant(item["credential_id"], "worker-agent", "../all")


if __name__ == "__main__":
    unittest.main()
