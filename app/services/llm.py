"""One place to build the chat-completions client for the configured AI provider.

Both providers go through the `openai` SDK. Gemini uses Google's official
OpenAI-compatibility endpoint (https://ai.google.dev/gemini-api/docs/openai).
Keys come from settings (environment / .env) and are never logged.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional, TypeVar

from app.config import settings
from app.services.tls import ssl_context

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# Backoff for rate limits / overload (and dropped connections): up to 4 attempts in total,
# waiting about 1s, 2s, 4s. Timeouts are not retried (each one already waited minutes).
RETRY_STATUS_CODES = {429, 503}
MAX_ATTEMPTS = 4
BACKOFF_BASE_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 30.0
REQUEST_TIMEOUT_SECONDS = 300.0  # a 5-minute audio chunk can take a while to transcribe

logger = logging.getLogger("loomed.ai")
T = TypeVar("T")


@dataclass(frozen=True)
class LLM:
    """A ready client plus the model name and provider it targets."""

    client: Any
    model: str
    provider: str

    @property
    def label(self) -> str:
        """What the UI shows for LLM output, e.g. "gemini / gemini-3.5-flash-lite"."""
        return f"{self.provider} / {self.model}"


def get_llm() -> Optional[LLM]:
    """Return a client for the active provider, or None when AI is not configured."""
    if settings.AI_MOCK:  # test environment: canned responses, no network, no quota
        from app.services.llm_mock import mock_llm

        return mock_llm()
    provider = settings.ai_provider()
    if not provider:
        return None
    try:
        import httpx
        from openai import OpenAI
    except ImportError:
        return None
    # Our own httpx client so the extra CA is trusted (verification stays on).
    # max_retries=0: retries are done by call_with_backoff, so they are not doubled.
    http_client = httpx.Client(verify=ssl_context(), timeout=REQUEST_TIMEOUT_SECONDS)
    common = {"max_retries": 0, "timeout": REQUEST_TIMEOUT_SECONDS, "http_client": http_client}
    if provider == "gemini":
        client = OpenAI(api_key=settings.GEMINI_API_KEY, base_url=GEMINI_OPENAI_BASE_URL, **common)
    else:
        client = OpenAI(api_key=settings.OPENAI_API_KEY, **common)
    return LLM(client=client, model=settings.ai_model(), provider=provider)


def _status_code(exc: BaseException) -> Optional[int]:
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    return code if isinstance(code, int) else None


def _is_dropped_connection(exc: BaseException) -> bool:
    """openai.APIConnectionError (connection reset / refused), but not APITimeoutError."""
    names = {cls.__name__ for cls in type(exc).__mro__}
    return "APIConnectionError" in names and "APITimeoutError" not in names


class QuotaExhaustedError(RuntimeError):
    """A 429 whose quota resets far in the future (e.g. a daily free-tier limit): retrying is pointless."""

    status_code = 429


def _retry_after_seconds(exc: BaseException) -> Optional[float]:
    """Retry-After header, or Google's RetryInfo.retryDelay ("81756s") in the error body."""
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        value = headers.get("retry-after")
        if value is not None:
            return float(value)
    except (TypeError, ValueError):
        pass
    body = getattr(exc, "body", None)
    if body is not None:
        match = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', json.dumps(body))
        if match:
            return float(match.group(1))
    return None


def _quota_summary(exc: BaseException) -> str:
    text = json.dumps(getattr(exc, "body", None) or "")
    quota = re.search(r'"quotaId":\s*"([^"]+)"', text)
    limit = re.search(r'"quotaValue":\s*"([^"]+)"', text)
    parts = [quota.group(1) if quota else "quota"] + ([f"limit {limit.group(1)}"] if limit else [])
    return ", ".join(parts)


def call_with_backoff(
    fn: Callable[[], T],
    *,
    what: str = "AI call",
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = MAX_ATTEMPTS,
) -> T:
    """Run fn(); on HTTP 429/503 or a dropped connection, wait (exponential backoff,
    honouring Retry-After) and retry."""
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            code = _status_code(exc)
            retryable = code in RETRY_STATUS_CODES or _is_dropped_connection(exc)
            if not retryable or attempt == attempts:
                raise
            delay = _retry_after_seconds(exc)
            if delay is not None and delay > MAX_BACKOFF_SECONDS and code == 429:
                raise QuotaExhaustedError(
                    f"{what}: provider quota exhausted ({_quota_summary(exc)}); it resets in about "
                    f"{delay / 3600:.1f} h. Not retrying."
                ) from exc
            if delay is None:
                delay = BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)) + random.uniform(0, 0.25)
            delay = min(MAX_BACKOFF_SECONDS, max(0.0, delay))
            reason = f"HTTP {code}" if code else type(exc).__name__
            logger.warning("%s got %s (attempt %d/%d); retrying in %.1fs", what, reason, attempt, attempts, delay)
            sleep(delay)
    raise RuntimeError("unreachable")  # pragma: no cover


def chat(llm: LLM, *, what: str = "chat completion", sleep: Callable[[float], None] = time.sleep, **kwargs: Any) -> Any:
    """chat.completions.create for the configured model, with backoff."""
    kwargs.setdefault("model", llm.model)
    return call_with_backoff(lambda: llm.client.chat.completions.create(**kwargs), what=what, sleep=sleep)
