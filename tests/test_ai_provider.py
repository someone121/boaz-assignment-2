"""AI provider selection (Gemini / OpenAI) and Gemini audio transcription, all offline."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from app import config
from app.config import settings
from app.services import ai_service as ai_module
from app.services import llm as llm_module
from app.services.ai_service import GEMINI_AUDIO_CHUNK_SECONDS, ai_service
from app.services.llm import GEMINI_OPENAI_BASE_URL, LLM, get_llm


def _configure(monkeypatch, provider="", gemini="", openai="", model=""):
    monkeypatch.setattr(settings, "AI_PROVIDER", provider)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", gemini)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", openai)
    monkeypatch.setattr(settings, "AI_MODEL", model)


@pytest.mark.parametrize(
    "provider,gemini,openai,expected",
    [
        ("", "", "", ""),                    # nothing configured: offline
        ("", "g-key", "", "gemini"),         # default is Gemini when its key is set
        ("", "g-key", "o-key", "gemini"),    # Gemini wins when both keys exist
        ("", "", "o-key", "openai"),         # OpenAI still works on its own
        ("openai", "g-key", "o-key", "openai"),
        ("OpenAI", "g-key", "o-key", "openai"),
        ("openai", "g-key", "", ""),         # explicit choice without its key: no silent switch
        ("gemini", "", "o-key", ""),
        ("claude", "g-key", "o-key", ""),    # unknown provider: offline
    ],
)
def test_provider_resolution(monkeypatch, provider, gemini, openai, expected):
    _configure(monkeypatch, provider, gemini, openai)
    assert settings.ai_provider() == expected


def test_default_and_custom_models(monkeypatch):
    _configure(monkeypatch, gemini="g-key")
    assert settings.ai_model() == "gemini-3.5-flash-lite"
    _configure(monkeypatch, openai="o-key")
    assert settings.ai_model() == "gpt-4o-mini"
    _configure(monkeypatch, gemini="g-key", model="gemini-3.8-flash")
    assert settings.ai_model() == "gemini-3.8-flash"


def test_gemini_client_uses_openai_compatibility_endpoint(monkeypatch):
    _configure(monkeypatch, gemini="test-gemini-key")
    llm = get_llm()
    assert llm.provider == "gemini"
    assert llm.model == "gemini-3.5-flash-lite"
    assert str(llm.client.base_url) == GEMINI_OPENAI_BASE_URL
    assert llm.client.api_key == "test-gemini-key"


def test_openai_client_uses_default_endpoint(monkeypatch):
    _configure(monkeypatch, provider="openai", openai="test-openai-key")
    llm = get_llm()
    assert llm.provider == "openai"
    assert "generativelanguage" not in str(llm.client.base_url)


def test_no_client_without_keys(monkeypatch):
    _configure(monkeypatch)
    assert get_llm() is None


def test_dotenv_reader_only_takes_ai_names(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# comment\nGEMINI_API_KEY='abc'\nexport AI_MODEL=\"gemini-3.6-flash\"\n"
        "DATABASE_URL=sqlite:///elsewhere.db\nAI_PROVIDER = gemini\n",
        encoding="utf-8",
    )
    values = config._read_dotenv(env, config.AI_ENV_NAMES)
    assert values == {"GEMINI_API_KEY": "abc", "AI_MODEL": "gemini-3.6-flash", "AI_PROVIDER": "gemini"}


def test_offset_transcript_lines_shifts_chunk_timestamps():
    text = "[00:05] First idea.\n01:10 - Second idea.\n\n[0:01:30] Third.\nNo timestamp here."
    lines = ai_service._offset_transcript_lines(text, 300)
    assert lines == [
        "[05:05] First idea.",
        "[06:10] Second idea.",
        "[06:30] Third.",
        "[05:00] No timestamp here.",
    ]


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


def _fake_llm(replies):
    completions = _FakeCompletions(replies)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return LLM(client=client, model="gemini-3.8-flash", provider="gemini"), completions


def _fake_audio(monkeypatch, tmp_path, chunk_count):
    def extract(media_path, wav_path):
        wav_path.write_bytes(b"RIFF-fake-wav")
        return True

    def split(wav_path, out_dir, seconds):
        out_dir.mkdir(parents=True, exist_ok=True)
        chunks = []
        for i in range(chunk_count):
            chunk = out_dir / f"chunk_{i:04d}.wav"
            chunk.write_bytes(f"chunk-{i}".encode())
            chunks.append(chunk)
        return chunks

    monkeypatch.setattr(ai_service, "_extract_audio_with_ffmpeg", staticmethod(extract))
    monkeypatch.setattr(ai_service, "_split_wav", staticmethod(split))


def test_gemini_transcribes_audio_in_chunks(monkeypatch, tmp_path):
    llm, completions = _fake_llm(["[00:02] Welcome to week six.", "[00:10] Now the Strategy pattern."])
    monkeypatch.setattr(ai_module, "get_llm", lambda: llm)
    _fake_audio(monkeypatch, tmp_path, chunk_count=2)
    media = tmp_path / "lecture.mp4"
    media.write_bytes(b"fake")

    transcript, available, mode = ai_service.extract_transcript("lecture.mp4", media)

    assert available is True and mode == "gemini_audio"
    offset = GEMINI_AUDIO_CHUNK_SECONDS
    assert transcript.splitlines() == [
        "[00:02] Welcome to week six.",
        f"[{offset // 60:02d}:10] Now the Strategy pattern.",
    ]
    first = completions.calls[0]
    assert first["model"] == "gemini-3.8-flash"
    parts = first["messages"][0]["content"]
    assert parts[0]["type"] == "text"
    assert parts[1]["type"] == "input_audio"
    assert parts[1]["input_audio"]["format"] == "wav"
    assert parts[1]["input_audio"]["data"]  # base64 payload present


def test_gemini_failure_falls_back_to_unavailable(monkeypatch, tmp_path):
    llm, _ = _fake_llm([RuntimeError("quota exceeded")])
    monkeypatch.setattr(ai_module, "get_llm", lambda: llm)
    _fake_audio(monkeypatch, tmp_path, chunk_count=1)
    media = tmp_path / "lecture.mp3"
    media.write_bytes(b"fake")

    transcript, available, mode = ai_service.extract_transcript("lecture.mp3", media)

    # faster-whisper is not installed in the test environment.
    assert available is False and mode == "unavailable"
    assert "GEMINI_API_KEY" in transcript


def test_subtitles_never_call_the_llm(monkeypatch, tmp_path):
    def boom():
        raise AssertionError("LLM must not be used for subtitle parsing")

    monkeypatch.setattr(ai_module, "get_llm", boom)
    vtt = tmp_path / "talk.vtt"
    vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nHello class\n", encoding="utf-8")
    transcript, available, mode = ai_service.extract_transcript("talk.vtt", vtt)
    assert (transcript, available, mode) == ("[00:00:01] Hello class", True, "vtt")
