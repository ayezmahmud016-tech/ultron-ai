import unittest
from types import SimpleNamespace

from ultron_core.live_voice import (
    LIVE_VOICE_INSTRUCTIONS, LiveVoiceError, OpenAILiveVoiceProvider,
)


class FakeLive:
    def __init__(self, response=None, error=None):
        self.response = response or SimpleNamespace(
            session=SimpleNamespace(id="live_test"),
            transport=SimpleNamespace(sdp="v=0\r\ns=answer\r\n"))
        self.error = error
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self, live):
        self.live = live


class LiveVoiceProviderTests(unittest.TestCase):
    def test_creates_webrtc_session_without_exposing_main_key(self):
        live = FakeLive()
        provider = OpenAILiveVoiceProvider(client=FakeClient(live))
        result = provider.create_session(sdp_offer="v=0\r\ns=offer\r\n", owner_id="owner-123")
        self.assertEqual(result.session_id, "live_test")
        self.assertEqual(result.sdp_answer, "v=0\r\ns=answer\r\n")
        self.assertEqual(result.model, "gpt-live-1.1")
        self.assertEqual(result.voice, "marin")
        call = live.calls[0]
        self.assertEqual(call["transport"]["type"], "webrtc")
        self.assertEqual(call["transport"]["sdp"], "v=0\r\ns=offer\r\n")
        self.assertEqual(call["session"]["model"], "gpt-live-1.1")
        self.assertEqual(call["session"]["audio"]["output"]["voice"], "marin")
        self.assertFalse(call["session"]["store"])
        self.assertEqual(len(call["session"]["safety_identifier"]), 64)
        self.assertIn("Bangla", LIVE_VOICE_INSTRUCTIONS)
        self.assertNotIn("api_key", call)

    def test_custom_approved_voice_can_be_selected(self):
        provider = OpenAILiveVoiceProvider(client=FakeClient(FakeLive()), voice="nira")
        self.assertEqual(provider.voice, "nira")

    def test_unsupported_voice_and_model_are_rejected(self):
        with self.assertRaises(ValueError):
            OpenAILiveVoiceProvider(client=FakeClient(FakeLive()), voice="ultron")
        with self.assertRaises(ValueError):
            OpenAILiveVoiceProvider(client=FakeClient(FakeLive()), voice="onyx")
        with self.assertRaises(ValueError):
            OpenAILiveVoiceProvider(client=FakeClient(FakeLive()), model="unknown-model")

    def test_invalid_offer_and_owner_are_rejected(self):
        provider = OpenAILiveVoiceProvider(client=FakeClient(FakeLive()))
        with self.assertRaises(ValueError):
            provider.create_session(sdp_offer="", owner_id="owner")
        with self.assertRaises(ValueError):
            provider.create_session(sdp_offer="v=0", owner_id="")

    def test_provider_failure_is_redacted(self):
        provider = OpenAILiveVoiceProvider(
            client=FakeClient(FakeLive(error=RuntimeError("private SDP and API key"))))
        with self.assertRaises(LiveVoiceError) as caught:
            provider.create_session(sdp_offer="v=0", owner_id="owner")
        self.assertNotIn("private SDP", str(caught.exception))

    def test_malformed_provider_response_is_rejected(self):
        provider = OpenAILiveVoiceProvider(
            client=FakeClient(FakeLive(response={"session": {}, "transport": {}})))
        with self.assertRaises(LiveVoiceError):
            provider.create_session(sdp_offer="v=0", owner_id="owner")


    def test_hangup_uses_provider_session_id(self):
        calls = []
        client = SimpleNamespace(live=SimpleNamespace(
            sessions=SimpleNamespace(hangup=lambda session_id: calls.append(session_id))))
        provider = OpenAILiveVoiceProvider(client=client)
        provider.hangup_session("live_test")
        self.assertEqual(calls, ["live_test"])

    def test_hangup_provider_error_is_redacted(self):
        def fail(session_id):
            raise RuntimeError("private provider details")
        client = SimpleNamespace(live=SimpleNamespace(
            sessions=SimpleNamespace(hangup=fail)))
        provider = OpenAILiveVoiceProvider(client=client)
        with self.assertRaises(LiveVoiceError) as caught:
            provider.hangup_session("live_test")
        self.assertNotIn("private provider details", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
