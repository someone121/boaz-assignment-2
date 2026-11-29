"""Mock AI provider for the test environment (AI_MOCK=1): canned responses, no network, no quota.

It answers the same chat-completions calls the real providers get:
  - audio (input_audio part)          -> the expected transcript fixture (transcript.txt)
  - homework review (response_format) -> a review JSON derived from the repo metrics in the prompt
  - lecture summary / chunk notes     -> the summary fixture (summary.md)

Failure scenarios are triggered by markers in the input text (e.g. a test repo's README):
  MOCK_SCENARIO: 503_ONCE        every other call with this input fails with HTTP 503 (the backoff retries it)
  MOCK_SCENARIO: MALFORMED_JSON  the review reply is never valid JSON (-> llm_parse_error after the retry)
  MOCK_SCENARIO: QUOTA           HTTP 429 with a daily-quota RetryInfo (-> fails fast, llm_error)
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.config import settings
from app.services.llm import LLM

MOCK_MODEL = "mock-llm"
_calls: dict[str, int] = {}
_lock = threading.Lock()


class MockAPIError(Exception):
    """Shaped like openai.APIStatusError: status_code, body and response.headers."""

    def __init__(self, status_code: int, message: str, body: Any = None):
        super().__init__(f"Error code: {status_code} - {message}")
        self.status_code = status_code
        self.body = body
        self.response = SimpleNamespace(status_code=status_code, headers={})


def _fixture(name: str) -> str:
    return (Path(settings.AI_MOCK_FIXTURES) / name).read_text(encoding="utf-8")


def _flatten(messages: list[dict]) -> tuple[str, bool]:
    texts, has_audio = [], False
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            for part in content:
                if part.get("type") == "text":
                    texts.append(part.get("text", ""))
                elif part.get("type") == "input_audio":
                    has_audio = True
    return "\n".join(texts), has_audio


def _reply(text: str) -> Any:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=0, completion_tokens=len(text) // 4, total_tokens=len(text) // 4),
    )


def _review_json(prompt: str) -> str:
    files = re.search(r"Files \((\d+) total, (\d+) tests, (\d+) LOC\)", prompt)
    readme = re.search(r"README \((\d+) chars\)", prompt)
    n_files, n_tests, loc = (int(g) for g in files.groups()) if files else (1, 0, 0)
    readme_chars = int(readme.group(1)) if readme else 0
    scores = {
        "correctness": min(20, 12 + loc // 25),
        "design_oop": min(20, 10 + n_files * 2),
        "code_quality": 15 if n_tests else 12,
        "tests": min(20, 4 + n_tests * 6),
        "documentation": min(20, 3 + readme_chars // 40),
    }
    criteria = {
        key: {"score": score, "feedback": f"[TEST DATA mock] {key.replace('_', ' ')} scored from repo metrics."}
        for key, score in scores.items()
    }
    return json.dumps({
        "criteria": criteria,
        "overall_feedback": (
            f"[TEST DATA mock review] {n_files} files, {n_tests} test files, {loc} LOC, "
            f"README {readme_chars} chars."
        ),
    })


class _Completions:
    def create(self, **kwargs: Any) -> Any:
        prompt, has_audio = _flatten(kwargs.get("messages", []))
        key = hashlib.sha256(prompt.encode("utf-8", "ignore")).hexdigest()
        with _lock:
            _calls[key] = _calls.get(key, 0) + 1
            count = _calls[key]

        if "MOCK_SCENARIO: QUOTA" in prompt:
            raise MockAPIError(429, "RESOURCE_EXHAUSTED (mock)", body=[{"error": {"code": 429, "details": [
                {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
                    {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier (mock)", "quotaValue": "20"}]},
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "7200s"}]}}])
        if "MOCK_SCENARIO: 503_ONCE" in prompt and count % 2 == 1:
            raise MockAPIError(503, "The model is overloaded (mock).")
        if has_audio:
            return _reply(_fixture("transcript.txt"))
        if kwargs.get("response_format"):
            if "MOCK_SCENARIO: MALFORMED_JSON" in prompt:
                return _reply("Sure! Here is the review: {criteria: correctness = 15, design_oop: [unfinished")
            return _reply(_review_json(prompt))
        if "lecture summary" in prompt.lower():
            return _reply(_fixture("summary.md"))
        return _reply("[TEST DATA mock] chunk notes: Strategy pattern, interfaces, tests.")


def mock_llm() -> LLM:
    client = SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))
    return LLM(client=client, model=MOCK_MODEL, provider="mock")
