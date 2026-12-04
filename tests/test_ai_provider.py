import unittest
from unittest import mock
from types import SimpleNamespace

from ultron_core.ai_provider import AIProviderError, OpenAIResponsesProvider


class FakeResponses:
    def __init__(self, response=None, error=None):
        self.response = response or SimpleNamespace(output_text="  Hello from ULTRON.  ", id="resp_test")
        self.error = error
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self, responses):
        self.responses = responses


class AIProviderTests(unittest.TestCase):
    def test_responses_api_call_uses_private_non_stored_request(self):
        responses = FakeResponses()
        provider = OpenAIResponsesProvider(model="test-model", client=FakeClient(responses))
        result = provider.generate("Hello", max_output_tokens=256)
        self.assertEqual(result.text, "Hello from ULTRON.")
        self.assertEqual(result.provider, "openai")
        self.assertEqual(result.model, "test-model")
        self.assertEqual(result.response_id, "resp_test")
        self.assertFalse(responses.calls[0]["store"])
        self.assertEqual(responses.calls[0]["input"], "Hello")
        self.assertEqual(responses.calls[0]["max_output_tokens"], 256)
        self.assertIn("Bangla", responses.calls[0]["instructions"])

    def test_system_instructions_are_configurable(self):
        responses = FakeResponses()
        provider = OpenAIResponsesProvider(client=FakeClient(responses))
        provider.generate("Hi", system_instructions="Custom safe persona")
        self.assertEqual(responses.calls[0]["instructions"], "Custom safe persona")

    def test_provider_errors_are_redacted(self):
        responses = FakeResponses(error=RuntimeError("secret api key and request body"))
        provider = OpenAIResponsesProvider(client=FakeClient(responses))
        with self.assertRaises(AIProviderError) as caught:
            provider.generate("Hi")
        self.assertNotIn("secret api key", str(caught.exception))

    def test_empty_provider_output_is_rejected(self):
        responses = FakeResponses(response=SimpleNamespace(output_text="", id="resp_empty"))
        provider = OpenAIResponsesProvider(client=FakeClient(responses))
        with self.assertRaises(AIProviderError):
            provider.generate("Hi")

    def test_input_and_token_limits_are_enforced(self):
        provider = OpenAIResponsesProvider(client=FakeClient(FakeResponses()))
        with self.assertRaises(ValueError):
            provider.generate(" ")
        with self.assertRaises(ValueError):
            provider.generate("Hi", max_output_tokens=1)
        with self.assertRaises(ValueError):
            provider.generate("x" * 50001)

    def test_api_key_is_required_without_injected_client(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(ValueError):
                OpenAIResponsesProvider(api_key="", model="test-model")


if __name__ == "__main__":
    unittest.main()
