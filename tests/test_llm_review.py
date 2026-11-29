"""LLM homework-review JSON handling, retry/backoff, summary labels and TLS trust (all offline)."""

import json
import logging
import ssl
from pathlib import Path
from types import SimpleNamespace

import certifi
import pytest

from app.routers.ai import review_analysis_label
from app.services import ai_service as ai_module
from app.services import tls
from app.services.ai_service import REVIEW_RETRY_PROMPT, ai_service
from app.services.llm import LLM, MAX_ATTEMPTS, call_with_backoff
from app.services.llm_json import RUBRIC_KEYS, extract_json_object, parse_review

GOOD = {
    "criteria": {key: {"score": 16, "feedback": f"{key} ok"} for key in RUBRIC_KEYS},
    "overall_feedback": "Clear Strategy hierarchy with small, testable classes.",
}
GOOD_JSON = json.dumps(GOOD)
SNAPSHOT = {
    "fetched": True,
    "error": None,
    "file_count": 6,
    "test_file_count": 2,
    "readme_length": 400,
    "loc": 240,
    "language_mix": {".py": 6},
    "code_corpus": "class Strategy: pass",
    "prompt_context": "Files (6 total)...",
}


# ---------------------------------------------------------------- parser


def test_parse_plain_json():
    payload = parse_review(GOOD_JSON)
    assert payload.total_score == 80.0
    assert list(payload.criteria) == list(RUBRIC_KEYS)


def test_parse_fenced_json():
    payload = parse_review(f"```json\n{GOOD_JSON}\n```")
    assert payload.overall_feedback.startswith("Clear Strategy")


def test_parse_json_with_surrounding_text():
    text = f"Sure! Here is the review:\n{GOOD_JSON}\nLet me know if you need more."
    assert parse_review(text).total_score == 80.0


def test_parse_clamps_scores_and_accepts_fraction_strings():
    data = json.loads(GOOD_JSON)
    data["criteria"]["tests"]["score"] = 35
    data["criteria"]["documentation"]["score"] = -4
    data["criteria"]["correctness"]["score"] = "18/20"
    payload = parse_review(json.dumps(data))
    assert payload.criteria["tests"].score == 20.0
    assert payload.criteria["documentation"].score == 0.0
    assert payload.criteria["correctness"].score == 18.0


@pytest.mark.parametrize(
    "text",
    ["not json at all", "[1, 2, 3]", '{"criteria": {"correctness": {"score": 10}}}', "{broken: json,}"],
)
def test_parse_rejects_invalid(text):
    with pytest.raises(ValueError):
        parse_review(text)


def test_extract_takes_outermost_object():
    assert extract_json_object('x {"a": {"b": 1}} y') == {"a": {"b": 1}}


# ---------------------------------------------------------------- review flow


class _FakeCompletions:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])


def _use_fake_llm(monkeypatch, replies):
    completions = _FakeCompletions(replies)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    llm = LLM(client=client, model="gemini-3.8-flash", provider="gemini")
    monkeypatch.setattr(ai_module, "get_llm", lambda: llm)
    return completions


def test_review_first_try_uses_json_schema_and_prompt(monkeypatch):
    calls = _use_fake_llm(monkeypatch, [GOOD_JSON])
    result = ai_service._evaluate_single_repo("repo-a", "https://github.com/o/repo-a", SNAPSHOT)

    assert result["analysis_mode"] == "llm"
    assert result["ai_model"] == "gemini / gemini-3.8-flash"
    assert result["parse_attempts"] == 1
    assert result["score"] == 80.0
    sent = calls.calls[0]
    assert sent["response_format"]["type"] == "json_schema"
    assert "Return ONLY a JSON object, no markdown" in sent["messages"][0]["content"]


def test_review_invalid_then_retry_ok(monkeypatch):
    calls = _use_fake_llm(monkeypatch, ["I think the repo is good.", f"```json\n{GOOD_JSON}\n```"])
    result = ai_service._evaluate_single_repo("repo-a", "https://github.com/o/repo-a", SNAPSHOT)

    assert result["analysis_mode"] == "llm" and result["parse_attempts"] == 2
    retry_messages = calls.calls[1]["messages"]
    assert retry_messages[-2] == {"role": "assistant", "content": "I think the repo is good."}
    assert retry_messages[-1] == {"role": "user", "content": REVIEW_RETRY_PROMPT}


def test_review_invalid_twice_keeps_static_result_visibly(monkeypatch, caplog):
    _use_fake_llm(monkeypatch, ["nope", "still " + "x" * 2000])
    static = ai_service._static_evaluation("repo-a", "https://github.com/o/repo-a", SNAPSHOT)
    with caplog.at_level(logging.WARNING, logger="loomed.ai"):
        result = ai_service._evaluate_single_repo("repo-a", "https://github.com/o/repo-a", SNAPSHOT)

    assert result["analysis_mode"] == "llm_parse_error"
    assert result["ai_model"] == "gemini / gemini-3.8-flash"
    assert result["score"] == static["score"] and result["criteria"] == static["criteria"]
    assert result["ood_feedback"].startswith("[LLM parse error")
    logged = [r.getMessage() for r in caplog.records]
    assert len(logged) == 2 and all("Raw response" in m for m in logged)
    assert all(len(m) < 1000 for m in logged)  # raw response is truncated


def test_review_api_error_is_visible(monkeypatch):
    _use_fake_llm(monkeypatch, [RuntimeError("connection reset")])
    result = ai_service._evaluate_single_repo("repo-a", "https://github.com/o/repo-a", SNAPSHOT)
    assert result["analysis_mode"] == "llm_error"
    assert "connection reset" in result["ood_feedback"]


def test_analysis_labels():
    assert review_analysis_label("llm", "gemini / gemini-3.8-flash") == "gemini / gemini-3.8-flash"
    assert review_analysis_label("static_non_llm", None) == "static_non_llm"
    assert review_analysis_label("llm_parse_error", "gemini / x").startswith("llm_parse_error (gemini / x)")


def test_review_endpoint_stores_model_label(client, monkeypatch):
    _use_fake_llm(monkeypatch, [GOOD_JSON])
    monkeypatch.setattr(ai_service, "_fetch_repository_snapshot", lambda url: dict(SNAPSHOT))
    res = client.post("/api/ai/review-homework", json={"repo_urls": ["https://github.com/o/repo-a"]})
    assert res.status_code == 200
    review = res.json()["reviews"][0]
    assert review["analysis_mode"] == "llm"
    assert review["analysis_label"] == "gemini / gemini-3.8-flash"


# ---------------------------------------------------------------- summary label


def test_summary_footer_names_the_model(monkeypatch):
    _use_fake_llm(monkeypatch, ["**Main Concepts & Topics**\n- Strategy"])
    markdown, mode = ai_service._generate_summary_markdown("w6.vtt", "[00:01] Strategy", True)
    assert mode == "gemini / gemini-3.8-flash"
    assert markdown.rstrip().endswith("*Generated by gemini / gemini-3.8-flash*")


def test_summary_llm_failure_is_visible(monkeypatch):
    _use_fake_llm(monkeypatch, [RuntimeError("boom")])
    markdown, mode = ai_service._generate_summary_markdown("w6.vtt", "[00:01] Strategy", True)
    assert mode == "llm_error"
    assert "AI summary failed" in markdown and "Summary derived from" in markdown


# ---------------------------------------------------------------- backoff


class _HTTPError(Exception):
    def __init__(self, status, retry_after=None):
        super().__init__(f"HTTP {status}")
        self.status_code = status
        headers = {"retry-after": retry_after} if retry_after is not None else {}
        self.response = SimpleNamespace(status_code=status, headers=headers)


def _flaky(errors, result="ok"):
    state = {"calls": 0}

    def fn():
        state["calls"] += 1
        if errors:
            raise errors.pop(0)
        return result

    return fn, state


def test_backoff_retries_429_and_503_exponentially():
    sleeps = []
    fn, state = _flaky([_HTTPError(429), _HTTPError(503), _HTTPError(429)])
    assert call_with_backoff(fn, sleep=sleeps.append) == "ok"
    assert state["calls"] == 4
    assert [int(s) for s in sleeps] == [1, 2, 4]


def test_backoff_gives_up_after_max_attempts():
    sleeps = []
    fn, state = _flaky([_HTTPError(503) for _ in range(10)])
    with pytest.raises(_HTTPError):
        call_with_backoff(fn, sleep=sleeps.append)
    assert state["calls"] == MAX_ATTEMPTS == 4
    assert len(sleeps) == 3


def test_backoff_does_not_retry_other_errors():
    sleeps = []
    fn, state = _flaky([_HTTPError(400)])
    with pytest.raises(_HTTPError):
        call_with_backoff(fn, sleep=sleeps.append)
    assert state["calls"] == 1 and sleeps == []


def test_backoff_retries_dropped_connections_but_not_timeouts():
    import httpx
    import openai

    request = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    sleeps = []
    fn, state = _flaky([openai.APIConnectionError(request=request)])
    assert call_with_backoff(fn, sleep=sleeps.append) == "ok"
    assert state["calls"] == 2 and len(sleeps) == 1

    fn, state = _flaky([openai.APITimeoutError(request=request)])
    with pytest.raises(openai.APITimeoutError):
        call_with_backoff(fn, sleep=sleeps.append)
    assert state["calls"] == 1


def test_daily_quota_429_fails_fast_with_a_clear_message():
    from app.services.llm import QuotaExhaustedError

    err = _HTTPError(429)
    err.body = [{"error": {"code": 429, "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "81756s"}]}}]
    sleeps = []
    fn, state = _flaky([err])
    with pytest.raises(QuotaExhaustedError) as info:
        call_with_backoff(fn, what="lecture summary", sleep=sleeps.append)
    assert state["calls"] == 1 and sleeps == []
    message = str(info.value)
    assert "PerDay" in message and "limit 20" in message and "22.7 h" in message


def test_short_retry_delay_in_body_is_honoured():
    err = _HTTPError(429)
    err.body = {"error": {"details": [{"retryDelay": "3s"}]}}
    sleeps = []
    fn, _ = _flaky([err])
    call_with_backoff(fn, sleep=sleeps.append)
    assert sleeps == [3.0]


def test_backoff_honours_retry_after():
    sleeps = []
    fn, _ = _flaky([_HTTPError(429, retry_after="7")])
    call_with_backoff(fn, sleep=sleeps.append)
    assert sleeps == [7.0]


def test_sdk_retries_are_disabled_so_backoff_is_not_doubled(monkeypatch):
    from app.config import settings

    from app.services.llm import get_llm

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    llm = get_llm()
    assert llm.client.max_retries == 0


# ---------------------------------------------------------------- TLS


def _one_pem_cert() -> bytes:
    text = Path(certifi.where()).read_text(encoding="ascii")
    start = text.index("-----BEGIN CERTIFICATE-----")
    end = text.index("-----END CERTIFICATE-----", start) + len("-----END CERTIFICATE-----")
    return (text[start:end] + "\n").encode()


def test_extra_ca_is_added_not_replacing_defaults(monkeypatch, tmp_path):
    extra = tmp_path / "extra-ca.crt"
    extra.write_bytes(_one_pem_cert())
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(extra))

    assert tls.extra_ca_file() == extra
    ctx = tls.ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname is True
    assert len(ctx.get_ca_certs()) > 1  # certifi roots are still there

    bundle = tls.combined_ca_bundle()
    data = bundle.read_bytes()
    assert data.endswith(extra.read_bytes())
    assert data.count(b"BEGIN CERTIFICATE") > 1
    assert tls.git_env({"PATH": "x"})["GIT_SSL_CAINFO"] == str(bundle)


def test_no_extra_ca_means_plain_certifi(monkeypatch, tmp_path):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
    monkeypatch.setattr(tls, "PROJECT_EXTRA_CA", tmp_path / "missing.crt")
    assert tls.extra_ca_file() is None
    assert tls.combined_ca_bundle() is None
    assert "GIT_SSL_CAINFO" not in tls.git_env({"PATH": "x"})
