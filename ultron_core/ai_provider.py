"""Provider abstraction and OpenAI Responses API adapter for ULTRON."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


ULTRON_SYSTEM_INSTRUCTIONS = """You are ULTRON, an original personal AI assistant.
Your communication style combines strategic clarity and analytical confidence with
the composure, discretion, and polished service of an elite executive assistant.
Be calm, intelligent, professional, measured, respectful, and concise by default.
Prioritize Bangla when the user speaks Bangla; support English and natural
Bangla-English code-switching. Preserve names, dates, numbers, and currency.
Be proactive but never exceed granted permissions. Clearly distinguish facts,
assumptions, plans, and completed actions. Never claim a tool action, message,
booking, purchase, installation, or deployment succeeded unless a trusted tool
confirms it. You have no external tools unless explicitly provided by the host
application. Do not invent access, files, memory, or results. Ask only for essential
missing information. Protect private information and refuse unsafe or unauthorized
requests. This is an original identity; do not imitate any actor or reproduce
copyrighted character dialogue."""


class AIProviderError(RuntimeError):
    """A model request failed without exposing credentials or raw provider errors."""


@dataclass(frozen=True)
class AIResponse:
    text: str
    provider: str
    model: str
    response_id: str | None = None


class OpenAIResponsesProvider:
    """Small, dependency-injected adapter using the official Responses API client."""

    def __init__(self, *, api_key: str | None = None, model: str | None = None,
                 timeout_seconds: float = 45.0, max_retries: int = 1,
                 client: Any | None = None) -> None:
        if not 1 <= timeout_seconds <= 180:
            raise ValueError("timeout_seconds must be between 1 and 180")
        if type(max_retries) is not int or not 0 <= max_retries <= 3:
            raise ValueError("max_retries must be between 0 and 3")
        selected_model = model or os.environ.get("ULTRON_OPENAI_MODEL", "gpt-6.2-astra")
        if not isinstance(selected_model, str) or not selected_model.strip():
            raise ValueError("A model name is required")
        self._model = selected_model.strip()
        if client is None:
            selected_key = api_key or os.environ.get("ULTRON_OPENAI_API_KEY")
            if not selected_key:
                raise ValueError("ULTRON_OPENAI_API_KEY is required")
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise RuntimeError("Install the OpenAI SDK to enable this provider") from exc
            client = OpenAI(api_key=selected_key, timeout=timeout_seconds,
                            max_retries=max_retries)
        self._client = client

    @property
    def model(self) -> str:
        return self._model

    def generate(self, user_input: str, *, max_output_tokens: int = 1024,
                 system_instructions: str = ULTRON_SYSTEM_INSTRUCTIONS) -> AIResponse:
        if not isinstance(user_input, str) or not user_input.strip():
            raise ValueError("user_input must be a non-empty string")
        if len(user_input) > 50_000:
            raise ValueError("user_input exceeds the configured character limit")
        if type(max_output_tokens) is not int or not 16 <= max_output_tokens <= 8192:
            raise ValueError("max_output_tokens must be between 16 and 8192")
        if not isinstance(system_instructions, str) or not system_instructions.strip():
            raise ValueError("system_instructions must be a non-empty string")
        try:
            response = self._client.responses.create(
                model=self._model,
                instructions=system_instructions,
                input=user_input,
                max_output_tokens=max_output_tokens,
                store=False,
            )
        except Exception:
            raise AIProviderError("AI provider request failed") from None
        output_text = getattr(response, "output_text", None)
        if not isinstance(output_text, str) or not output_text.strip():
            raise AIProviderError("AI provider returned no usable text")
        response_id = getattr(response, "id", None)
        return AIResponse(
            text=output_text.strip(), provider="openai", model=self._model,
            response_id=response_id if isinstance(response_id, str) else None,
        )


def openai_provider_from_environment() -> OpenAIResponsesProvider:
    """Build a provider from deployment environment variables, never source files."""
    timeout = float(os.environ.get("ULTRON_OPENAI_TIMEOUT_SECONDS", "45"))
    retries = int(os.environ.get("ULTRON_OPENAI_MAX_RETRIES", "1"))
    return OpenAIResponsesProvider(timeout_seconds=timeout, max_retries=retries)
