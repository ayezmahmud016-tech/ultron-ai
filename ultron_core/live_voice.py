"""Server-side GPT-Live WebRTC session creation for ULTRON voice clients."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import Any


LIVE_VOICE_INSTRUCTIONS = """You are ULTRON, the owner's calm, intelligent, professional voice assistant.
Speak Bangla by default in natural, clear Bangladeshi Bangla. If the owner speaks
English, reply in English. Follow clear language switches and allow natural
Bangla-English code-switching. Use measured pacing, a warm-neutral tone, and
concise answers. Be composed, discreet, analytical, respectful, and proactive.
Do not imitate any actor or copyrighted character voice or dialogue.
This session is the conversational voice layer only. No business tools, device
controls, accounts, files, payments, or backend actions are connected yet.
Never claim to have performed an action. If asked to do something requiring an
external action, explain that the relevant ULTRON capability is not connected.
Never ask the owner to share passwords, PINs, or one-time codes aloud. Make clear
that this is an AI-generated voice assistant."""


class LiveVoiceError(RuntimeError):
    """Live voice session creation failed without exposing provider details."""


@dataclass(frozen=True)
class LiveVoiceSession:
    session_id: str
    sdp_answer: str
    model: str
    voice: str


class OpenAILiveVoiceProvider:
    """Create server-owned GPT-Live WebRTC sessions; the API key stays server-side."""

    VOICES = frozenset({
        "alloy", "ash", "ballad", "beacon", "bossa", "brise", "calandria",
        "cedar", "cinder", "compas", "coral", "delta", "destello", "echo",
        "flitz", "gleam", "halo", "harema", "hornero", "juni", "luciernaga",
        "marin", "meridian", "nira", "noeul", "nuri", "pearl",
        "quartz", "ripple", "sage", "shida", "shimmer", "sillage", "stone",
        "tempo", "verse", "vesper", "willow",
    })

    def __init__(self, *, api_key: str | None = None, model: str | None = None,
                 voice: str | None = None, client: Any | None = None) -> None:
        self._model = model or os.environ.get("ULTRON_LIVE_MODEL", "gpt-live-1.1")
        self._voice = voice or os.environ.get("ULTRON_LIVE_VOICE", "marin")
        if self._model != "gpt-live-1.1":
            raise ValueError("Only the reviewed GPT-Live 1.1 model is enabled")
        if self._voice not in self.VOICES:
            raise ValueError("Unsupported Live voice")
        if client is None:
            selected_key = api_key or os.environ.get("ULTRON_OPENAI_API_KEY")
            if not selected_key:
                raise ValueError("ULTRON_OPENAI_API_KEY is required")
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise RuntimeError("Install the OpenAI SDK to enable Live voice") from exc
            client = OpenAI(api_key=selected_key, timeout=30.0, max_retries=1)
        self._client = client

    @property
    def model(self) -> str:
        return self._model

    @property
    def voice(self) -> str:
        return self._voice

    @staticmethod
    def _value(obj: Any, name: str) -> Any:
        if isinstance(obj, dict):
            return obj.get(name)
        return getattr(obj, name, None)

    def hangup_session(self, session_id: str) -> None:
        if not isinstance(session_id, str) or not session_id.strip() or len(session_id) > 128:
            raise ValueError("A valid Live session ID is required")
        try:
            self._client.live.sessions.hangup(session_id)
        except Exception:
            raise LiveVoiceError("Live voice session could not be ended") from None

    def create_session(self, *, sdp_offer: str, owner_id: str) -> LiveVoiceSession:
        if not isinstance(sdp_offer, str) or not sdp_offer.strip() or len(sdp_offer) > 100_000:
            raise ValueError("A valid WebRTC SDP offer is required")
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("A valid authenticated owner ID is required")
        safety_identifier = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()
        session_config = {
            "model": self._model,
            "instructions": LIVE_VOICE_INSTRUCTIONS,
            "audio": {"output": {"voice": self._voice}},
            "safety_identifier": safety_identifier,
            "store": False,
        }
        transport = {"type": "webrtc", "sdp": sdp_offer}
        try:
            response = self._client.live.create(
                session=session_config,
                transport=transport,
            )
        except Exception:
            raise LiveVoiceError("Live voice session could not be created") from None
        session = self._value(response, "session")
        transport_result = self._value(response, "transport")
        session_id = self._value(session, "id")
        sdp_answer = self._value(transport_result, "sdp")
        if not isinstance(session_id, str) or not session_id:
            raise LiveVoiceError("Live provider returned an invalid session")
        if not isinstance(sdp_answer, str) or not sdp_answer.strip():
            raise LiveVoiceError("Live provider returned an invalid WebRTC answer")
        return LiveVoiceSession(
            session_id=session_id,
            sdp_answer=sdp_answer,
            model=self._model,
            voice=self._voice,
        )


def live_voice_provider_from_environment() -> OpenAILiveVoiceProvider:
    """Build the Live provider from server-only environment configuration."""
    return OpenAILiveVoiceProvider()
