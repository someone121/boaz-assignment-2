"""Test-environment hooks: mock AI (AI_MOCK) and the local repo mirror. All offline, TEST DATA only."""

import pytest

from app.config import settings
from app.services.ai_service import ai_service
from app.services.llm import QuotaExhaustedError, get_llm


@pytest.fixture()
def mock_ai(monkeypatch):
    monkeypatch.setattr(settings, "AI_MOCK", True)
    return get_llm()


def test_hooks_are_off_by_default():
    assert settings.AI_MOCK is False and settings.LOOMED_ENV == "" and settings.REPO_MIRROR_DIR == ""


def test_health_has_no_test_fields_by_default(client):
    body = client.get("/api/health").json()
    assert "environment" not in body and "ai_mock" not in body


def test_mock_llm_is_labelled_and_offline(mock_ai):
    assert mock_ai.provider == "mock" and mock_ai.label == "mock / mock-llm"


def test_mock_summary_and_review(mock_ai):
    markdown, mode = ai_service._generate_summary_markdown("t.vtt", "[00:01] TEST DATA", True)
    assert mode == "mock / mock-llm" and "## Main Concepts & Topics" in markdown
    snapshot = {"fetched": True, "error": None, "file_count": 4, "test_file_count": 2, "readme_length": 400, "loc": 120,
                "language_mix": {".py": 4}, "code_corpus": "", "prompt_context": "Files (4 total, 2 tests, 120 LOC):\nREADME (400 chars):"}
    review = ai_service._evaluate_single_repo("repo", "https://github.com/test-data-org/repo", snapshot)
    assert review["analysis_mode"] == "llm" and review["ai_model"] == "mock / mock-llm"


@pytest.mark.parametrize("marker,expected", [("MALFORMED_JSON", "llm_parse_error"), ("QUOTA", "llm_error"), ("503_ONCE", "llm")])
def test_mock_failure_scenarios(mock_ai, monkeypatch, marker, expected):
    monkeypatch.setattr("app.services.llm.time.sleep", lambda _s: None)
    snapshot = {"fetched": True, "error": None, "file_count": 1, "test_file_count": 0, "readme_length": 40, "loc": 3,
                "language_mix": {".py": 1}, "code_corpus": "", "prompt_context": f"README:\nMOCK_SCENARIO: {marker}\n"}
    review = ai_service._evaluate_single_repo("scenario", "https://github.com/test-data-org/scenario", snapshot)
    assert review["analysis_mode"] == expected
    if marker == "QUOTA":
        assert "quota exhausted" in review["ood_feedback"]


def test_quota_scenario_raises_quota_error(mock_ai):
    from app.services.llm import chat

    with pytest.raises(QuotaExhaustedError):
        chat(mock_ai, messages=[{"role": "user", "content": "MOCK_SCENARIO: QUOTA"}])


def test_repo_mirror_refuses_unknown_repos(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "REPO_MIRROR_DIR", str(tmp_path))
    snap = ai_service._fetch_repository_snapshot("https://github.com/test-data-org/missing")
    assert snap["fetched"] is False and "not in the local test mirror" in snap["error"]
