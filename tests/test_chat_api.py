import tempfile
import unittest
from pathlib import Path
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from ultron_core.ai_provider import AIResponse
from ultron_core.conversation_store import ConversationStore
from ultron_api import main as api


class FakeProvider:
    def __init__(self):
        self.inputs = []

    def generate(self, user_input, *, max_output_tokens=1024):
        self.inputs.append(user_input)
        return AIResponse("Reply " + str(len(self.inputs)), "test", "test-model", "resp-test")


class ChatApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ConversationStore(
            Path(self.temp.name) / "chat.sqlite3", Fernet.generate_key())
        self.provider = FakeProvider()
        self.old_store = api._conversation_store
        self.old_provider = api._ai_provider
        api.configure_conversation_store(self.store)
        api.configure_ai_provider(self.provider)
        api.app.dependency_overrides[api.current_owner] = lambda: {"owner_id": "owner-a"}
        self.client = TestClient(api.app)

    def tearDown(self):
        api.app.dependency_overrides.clear()
        api._conversation_store = self.old_store
        api._ai_provider = self.old_provider

    def test_chat_creates_and_reuses_owner_conversation(self):
        first = self.client.post("/v1/chat", json={"message": "Hello"})
        self.assertEqual(first.status_code, 200)
        conversation_id = first.json()["conversation_id"]
        second = self.client.post("/v1/chat", json={
            "message": "What did I say?", "conversation_id": conversation_id})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["conversation_id"], conversation_id)
        self.assertIn("Owner: Hello", self.provider.inputs[1])
        self.assertIn("ULTRON: Reply 1", self.provider.inputs[1])
        messages = self.store.get_messages("owner-a", conversation_id)
        self.assertEqual([m["role"] for m in messages],
                         ["user", "assistant", "user", "assistant"])

    def test_chat_rejects_foreign_conversation(self):
        conversation_id = self.store.create_conversation("owner-b")["conversation_id"]
        response = self.client.post("/v1/chat", json={
            "message": "Read that", "conversation_id": conversation_id})
        self.assertEqual(response.status_code, 404)

    def test_blank_message_is_rejected(self):
        response = self.client.post("/v1/chat", json={"message": "   "})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
