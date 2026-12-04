import os
import tempfile
import unittest
from pathlib import Path
from cryptography.fernet import Fernet

from ultron_core.conversation_store import ConversationStore, ConversationStoreError


class ConversationStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "conversations.sqlite3"
        self.key = Fernet.generate_key()
        self.store = ConversationStore(self.path, self.key)
        self.conversation = self.store.create_conversation("owner-a")["conversation_id"]

    def test_messages_round_trip_in_sequence(self):
        self.store.append_message("owner-a", self.conversation, "user", "Hello secret")
        self.store.append_message("owner-a", self.conversation, "assistant", "Hello owner")
        messages = self.store.get_messages("owner-a", self.conversation)
        self.assertEqual([item["role"] for item in messages], ["user", "assistant"])
        self.assertEqual(messages[0]["content"], "Hello secret")
        self.assertEqual(messages[1]["content"], "Hello owner")

    @unittest.skipUnless(os.name == "posix", "POSIX file permissions required")
    def test_database_file_is_private(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_message_bodies_are_encrypted_at_rest(self):
        self.store.append_message("owner-a", self.conversation, "user", "distinctive private phrase")
        raw = self.path.read_bytes()
        self.assertNotIn(b"distinctive private phrase", raw)

    def test_owner_cannot_read_or_append_to_another_owners_conversation(self):
        with self.assertRaises(ConversationStoreError):
            self.store.get_messages("owner-b", self.conversation)
        with self.assertRaises(ConversationStoreError):
            self.store.append_message("owner-b", self.conversation, "user", "intrusion")

    def test_conversation_listing_contains_metadata_only(self):
        self.store.append_message("owner-a", self.conversation, "user", "private body")
        items = self.store.list_conversations("owner-a")
        self.assertEqual(items[0]["conversation_id"], self.conversation)
        self.assertEqual(items[0]["message_count"], 1)
        self.assertNotIn("content", items[0])

    def test_recent_message_limit_preserves_chronological_order(self):
        for i in range(5):
            self.store.append_message("owner-a", self.conversation, "user", f"message-{i}")
        messages = self.store.get_messages("owner-a", self.conversation, limit=2)
        self.assertEqual([m["content"] for m in messages], ["message-3", "message-4"])

    def test_delete_removes_owner_conversation(self):
        self.store.append_message("owner-a", self.conversation, "user", "erase me")
        self.assertTrue(self.store.delete_conversation("owner-a", self.conversation))
        self.assertFalse(self.store.delete_conversation("owner-a", self.conversation))
        with self.assertRaises(ConversationStoreError):
            self.store.get_messages("owner-a", self.conversation)

    def test_role_and_content_validation(self):
        with self.assertRaises(ValueError):
            self.store.append_message("owner-a", self.conversation, "system", "not allowed")
        with self.assertRaises(ValueError):
            self.store.append_message("owner-a", self.conversation, "user", " ")

    def test_invalid_key_is_rejected(self):
        with self.assertRaises(ValueError):
            ConversationStore(self.path, b"bad-key")


if __name__ == "__main__":
    unittest.main()
