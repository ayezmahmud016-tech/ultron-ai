import os
import tempfile
import time
import unittest

from cryptography.fernet import Fernet

from ultron_core.credential_broker import CredentialBrokerError, UnixCredentialBroker
from ultron_core.credential_vault import CredentialVault, VaultError


@unittest.skipUnless(os.name == "posix" and hasattr(__import__("socket"), "SO_PEERCRED"),
                     "Linux SO_PEERCRED is required")
class CredentialBrokerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = CredentialVault(
            os.path.join(self.tmp.name, "vault.sqlite3"), Fernet.generate_key())
        self.credential = self.vault.store("service_token", "never-log-this-secret")
        self.vault.grant(self.credential["credential_id"], "research-agent", "read_api")
        self.socket_path = os.path.join(self.tmp.name, "broker.sock")
        self.broker = UnixCredentialBroker(
            self.vault, self.socket_path, b"x" * 32, ticket_ttl_seconds=5)
        self.broker.start()
        self.addCleanup(self.broker.close)

    def ticket(self, **overrides):
        values = dict(pid=os.getpid(), agent_id="research-agent",
                      credential_id=self.credential["credential_id"], purpose="read_api")
        values.update(overrides)
        return self.broker.issue_ticket(**values)

    def test_exact_pid_bound_grant_returns_secret(self):
        ticket = self.ticket()
        self.assertEqual(
            UnixCredentialBroker.request(self.socket_path, ticket),
            "never-log-this-secret")

    def test_ticket_is_one_use(self):
        ticket = self.ticket()
        self.assertEqual(UnixCredentialBroker.request(self.socket_path, ticket),
                         "never-log-this-secret")
        with self.assertRaises(CredentialBrokerError):
            UnixCredentialBroker.request(self.socket_path, ticket)

    def test_wrong_pid_is_denied(self):
        ticket = self.ticket(pid=os.getpid() + 10000)
        with self.assertRaises(CredentialBrokerError):
            UnixCredentialBroker.request(self.socket_path, ticket)

    def test_wrong_agent_or_purpose_is_denied_by_vault(self):
        bad_agent = self.ticket(agent_id="other-agent")
        with self.assertRaises(CredentialBrokerError):
            UnixCredentialBroker.request(self.socket_path, bad_agent)
        bad_purpose = self.ticket(purpose="send_money")
        with self.assertRaises(CredentialBrokerError):
            UnixCredentialBroker.request(self.socket_path, bad_purpose)

    def test_expired_ticket_is_denied(self):
        broker = UnixCredentialBroker(self.vault, os.path.join(self.tmp.name, "short.sock"),
                                      b"y" * 32, ticket_ttl_seconds=1)
        broker.start()
        self.addCleanup(broker.close)
        ticket = broker.issue_ticket(
            pid=os.getpid(), agent_id="research-agent",
            credential_id=self.credential["credential_id"], purpose="read_api")
        time.sleep(1.1)
        with self.assertRaises(CredentialBrokerError):
            UnixCredentialBroker.request(os.path.join(self.tmp.name, "short.sock"), ticket)


if __name__ == "__main__":
    unittest.main()
