"""LLM provider client service (Issue #18).

Isolated, configurable client for the LLM provider so that:

- the API key only lives in the backend (read from `LLM_API_KEY` in backend config),
- switching provider/model only needs configuration (`LLM_MODEL`, optional `LLM_BASE_URL`),
- provider failures are mapped to clean HTTP errors (502 / 504) per docs/api-contract.md,
  without leaking keys, raw provider bodies, or tracebacks,
- route/service code depends on the small `LLMClient` interface, which is easy to replace
  with `FakeLLMClient` in pytest (no API quota spent).

The default implementation talks to any OpenAI-compatible Chat Completions endpoint
(OpenAI, Groq, OpenRouter, Together, Gemini's OpenAI-compatible endpoint, local Ollama, ...).

Usage:

    from app.services.llm_client import get_llm_client
    from app.services.prompts import build_itinerary_messages

    client = get_llm_client()
    data = client.complete_json(build_itinerary_messages(trip_request))   # -> dict

FastAPI dependency override in tests:

    app.dependency_overrides[get_llm_client] = lambda: FakeLLMClient({"days": [...]})
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from abc import ABC, abstractmethod
from typing import Any

import httpx
from fastapi import HTTPException, status

from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults (can be overridden with environment variables, no code change needed)
# ---------------------------------------------------------------------------

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_TIMEOUT_SECONDS = 45.0  # frontend waits 60 s for /itineraries/* calls
DEFAULT_MAX_RETRIES = 2  # 1 initial attempt + 2 retries
DEFAULT_TEMPERATURE = 0.4
MAX_BACKOFF_SECONDS = 8.0

# Upstream status codes that are worth retrying (transient).
RETRYABLE_STATUS_CODES = frozenset({408, 409, 429, 500, 502, 503, 504})

Messages = list[dict[str, str]]


# ---------------------------------------------------------------------------
# Errors -> clean HTTP responses ({"detail": "..."})
# ---------------------------------------------------------------------------


class LLMServiceError(HTTPException):
    """LLM provider error or invalid output -> HTTP 502 (no secrets in the message)."""

    def __init__(self, detail: str = "The AI service is currently unavailable. Please try again.") -> None:
        super().__init__(status_code=status.HTTP_502_BAD_GATEWAY, detail=detail)


class LLMTimeoutError(HTTPException):
    """LLM provider did not answer in time -> HTTP 504."""

    def __init__(self, detail: str = "The AI service took too long to respond. Please try again.") -> None:
        super().__init__(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=detail)


class LLMNotConfiguredError(LLMServiceError):
    """LLM_API_KEY / LLM_MODEL missing in backend configuration -> HTTP 502."""

    def __init__(self) -> None:
        super().__init__(detail="The AI service is not configured on the server.")


# ---------------------------------------------------------------------------
# Interface (easy to mock in pytest)
# ---------------------------------------------------------------------------


class LLMClient(ABC):
    """Minimal interface the rest of the backend depends on."""

    @abstractmethod
    def complete(self, messages: Messages, *, json_mode: bool = True) -> str:
        """Send chat messages and return the raw text of the model's answer."""

    def complete_json(self, messages: Messages) -> dict[str, Any]:
        """Send chat messages and return the answer parsed as a JSON object."""
        return parse_json_object(self.complete(messages, json_mode=True))


class FakeLLMClient(LLMClient):
    """Test double: returns canned responses and records the messages it received."""

    def __init__(self, response: str | dict[str, Any] | list[str | dict[str, Any]]) -> None:
        items = response if isinstance(response, list) else [response]
        self._responses = [r if isinstance(r, str) else json.dumps(r) for r in items]
        self.calls: list[Messages] = []

    def complete(self, messages: Messages, *, json_mode: bool = True) -> str:
        self.calls.append(messages)
        index = min(len(self.calls) - 1, len(self._responses) - 1)
        return self._responses[index]


# ---------------------------------------------------------------------------
# OpenAI-compatible implementation
# ---------------------------------------------------------------------------


class OpenAICompatibleClient(LLMClient):
    """Chat Completions client with JSON mode, timeout, and bounded retries with backoff."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        temperature: float = DEFAULT_TEMPERATURE,
        transport: httpx.BaseTransport | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        if not api_key or not model:
            raise LLMNotConfiguredError()
        self._api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, max_retries)
        self.temperature = temperature
        self._transport = transport  # injectable for tests (httpx.MockTransport)
        self._sleep = sleep

    def __repr__(self) -> str:  # never show the key in logs / debug output
        return f"OpenAICompatibleClient(model={self.model!r}, base_url={self.base_url!r})"

    # -- public ---------------------------------------------------------------

    def complete(self, messages: Messages, *, json_mode: bool = True) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        data = self._post_with_retries("/chat/completions", payload)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            logger.warning("LLM response had an unexpected structure")
            raise LLMServiceError("The AI service returned an unexpected response.") from None
        if not isinstance(content, str) or not content.strip():
            raise LLMServiceError("The AI service returned an empty response.")
        return content

    # -- internals ------------------------------------------------------------

    def _post_with_retries(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        attempts = self.max_retries + 1
        last_was_timeout = False

        with httpx.Client(
            base_url=self.base_url, timeout=self.timeout, transport=self._transport
        ) as client:
            for attempt in range(1, attempts + 1):
                retry_after: float | None = None
                try:
                    response = client.post(path, json=payload, headers=headers)
                except httpx.TimeoutException:
                    last_was_timeout = True
                    logger.warning("LLM request timed out (attempt %d/%d)", attempt, attempts)
                except httpx.TransportError as exc:
                    last_was_timeout = False
                    logger.warning(
                        "LLM connection error %s (attempt %d/%d)",
                        type(exc).__name__, attempt, attempts,
                    )
                else:
                    last_was_timeout = False
                    if response.is_success:
                        try:
                            return response.json()
                        except ValueError:
                            raise LLMServiceError(
                                "The AI service returned an unexpected response."
                            ) from None

                    code = response.status_code
                    # Log only the status code: provider bodies may echo request data.
                    logger.warning("LLM provider returned HTTP %d (attempt %d/%d)", code, attempt, attempts)
                    if code in (401, 403):
                        raise LLMServiceError("The AI service rejected the server credentials.")
                    if code not in RETRYABLE_STATUS_CODES:
                        raise LLMServiceError()
                    retry_after = _parse_retry_after(response.headers.get("Retry-After"))

                if attempt < attempts:
                    self._sleep(_backoff_delay(attempt, retry_after))

        if last_was_timeout:
            raise LLMTimeoutError()
        raise LLMServiceError()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse the model output as a JSON object (tolerates ```json fences / extra text)."""
    cleaned = _CODE_FENCE.sub("", text.strip()).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMServiceError("The AI service returned invalid JSON.") from None
        try:
            data = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            raise LLMServiceError("The AI service returned invalid JSON.") from None
    if not isinstance(data, dict):
        raise LLMServiceError("The AI service returned invalid JSON.")
    return data


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def _backoff_delay(attempt: int, retry_after: float | None = None) -> float:
    """Exponential backoff with jitter (1s, 2s, 4s ...), capped at MAX_BACKOFF_SECONDS."""
    if retry_after is not None:
        return min(retry_after, MAX_BACKOFF_SECONDS)
    base = 2 ** (attempt - 1)
    return min(base + random.uniform(0, 0.5), MAX_BACKOFF_SECONDS)


def _setting(name: str, default: str) -> str:
    """Read an optional setting from config or environment."""
    value = getattr(settings, name, None) or os.getenv(name)
    return str(value) if value else default


# ---------------------------------------------------------------------------
# Factory / FastAPI dependency
# ---------------------------------------------------------------------------


class _UnconfiguredLLMClient(LLMClient):
    """Deferred error client so FastAPI validates auth/input before failing with 502."""

    def complete(self, messages: Messages, *, json_mode: bool = True) -> str:
        raise LLMNotConfiguredError()


def get_llm_client() -> LLMClient:
    """Build the configured LLM client (use as a FastAPI dependency: Depends(get_llm_client))."""
    if not settings.LLM_API_KEY or not settings.LLM_MODEL:
        return _UnconfiguredLLMClient()
    return OpenAICompatibleClient(
        api_key=settings.LLM_API_KEY,
        model=settings.LLM_MODEL,
        base_url=_setting("LLM_BASE_URL", DEFAULT_BASE_URL),
        timeout=float(_setting("LLM_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))),
        max_retries=int(_setting("LLM_MAX_RETRIES", str(DEFAULT_MAX_RETRIES))),
    )
