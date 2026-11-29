"""Application configuration and directory paths for Loomed."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = BASE_DIR / "uploads"
REPORTS_DIR = BASE_DIR / "reports"
STATIC_DIR = BASE_DIR / "static"

# AI settings come only from the environment or the project's .env (gitignored).
# Only these names are read from .env, so no other setting changes behaviour.
AI_ENV_NAMES = ("AI_PROVIDER", "AI_MODEL", "GEMINI_API_KEY", "OPENAI_API_KEY")
AI_PROVIDERS = ("gemini", "openai")
# Flash-Lite answers in seconds and has its own, roomier free-tier quota; "gemini-3.8-flash" is an
# optional higher-quality model that is slower and has a tighter daily quota (docs/tools-report.md §3).
DEFAULT_AI_MODELS = {"gemini": "gemini-3.5-flash-lite", "openai": "gpt-4o-mini"}


def _read_dotenv(path: Path, names: tuple[str, ...]) -> dict[str, str]:
    """Read selected KEY=VALUE lines from a .env file (no shell expansion)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        name, sep, value = line.partition("=")
        name = name.strip()
        if sep and name in names:
            values[name] = value.strip().strip("'\"")
    return values


_DOTENV_AI = _read_dotenv(BASE_DIR / ".env", AI_ENV_NAMES)


def _ai_env(name: str) -> str:
    """Environment variable first, then .env, else empty."""
    return (os.environ.get(name) or _DOTENV_AI.get(name) or "").strip()


class Settings:
    """KISS runtime settings loaded from environment variables."""

    APP_NAME: str = "Loomed"
    APP_VERSION: str = "1.0.0"
    DATABASE_URL: str = os.getenv("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'smartclass.db').as_posix()}")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "supersecret_kiss_key")
    OPENAI_API_KEY: str = _ai_env("OPENAI_API_KEY")
    GEMINI_API_KEY: str = _ai_env("GEMINI_API_KEY")
    # gemini | openai. Empty: gemini when GEMINI_API_KEY is set, else openai when OPENAI_API_KEY is set.
    AI_PROVIDER: str = _ai_env("AI_PROVIDER").lower()
    # Empty: gemini-3.5-flash-lite for Gemini, gpt-4o-mini for OpenAI.
    AI_MODEL: str = _ai_env("AI_MODEL")
    DEFAULT_LECTURER_ID: str = os.getenv("DEFAULT_LECTURER_ID", "111111111")
    DEFAULT_LECTURER_NAME: str = os.getenv("DEFAULT_LECTURER_NAME", "Default Lecturer")
    DEFAULT_LECTURER_PASSWORD: str = os.getenv("DEFAULT_LECTURER_PASSWORD", "admin123")
    QUIZ_TOKEN_TTL_SECONDS: int = 300
    DEFAULT_PRESENCE_THRESHOLD: float = 0.70
    DEMO_MODE: bool = os.getenv("DEMO_MODE", "").lower() in {"1", "true", "yes"}
    VIDEO_SAMPLE_INTERVAL_SECONDS: int = int(os.getenv("VIDEO_SAMPLE_INTERVAL_SECONDS", "5"))
    PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    # LAN IPv4 addresses of the Windows host, written to .env by start.ps1 (the container can't see them).
    HOST_LAN_IPS: str = os.getenv("HOST_LAN_IPS", "").strip()
    HOST_LAN_PORT: str = os.getenv("HOST_LAN_PORT", "8000").strip() or "8000"
    # Test-environment switches. Read from the process environment only (never from .env),
    # so the demo cannot pick them up by accident. See docs/testing-strategy.md.
    LOOMED_ENV: str = os.getenv("LOOMED_ENV", "").strip().lower()
    # AI_MOCK=1: canned AI responses from fixtures instead of a provider (no quota used).
    AI_MOCK: bool = os.getenv("AI_MOCK", "").strip().lower() in {"1", "true", "yes"}
    AI_MOCK_FIXTURES: str = os.getenv(
        "AI_MOCK_FIXTURES", str(BASE_DIR / "tests" / "fixtures" / "dummy" / "llm")
    )
    # Clone github.com/<owner>/<repo> from <dir>/<owner>/<repo>.git instead (offline test repos).
    REPO_MIRROR_DIR: str = os.getenv("LOOMED_REPO_MIRROR_DIR", "").strip()
    # The fake person detector may run ONLY when YOLO cannot load AND this is set (tests, demos without
    # YOLO). Its results are labelled detector_mode "mock" and the UI marks them as not a real count.
    ALLOW_MOCK_DETECTOR: bool = os.getenv("ALLOW_MOCK_DETECTOR", "").strip().lower() in {"1", "true", "yes"}
    # Upload size limits (MB): photos, audio/video recordings, documents (.xlsx/.csv/.vtt/.srt/.txt/.md).
    MAX_IMAGE_UPLOAD_MB: float = float(os.getenv("MAX_IMAGE_UPLOAD_MB", "20"))
    MAX_MEDIA_UPLOAD_MB: float = float(os.getenv("MAX_MEDIA_UPLOAD_MB", "1024"))
    MAX_DOCUMENT_UPLOAD_MB: float = float(os.getenv("MAX_DOCUMENT_UPLOAD_MB", "10"))

    def ai_provider(self) -> str:
        """The active AI provider ("gemini" / "openai"), or "" when no usable key is configured."""
        keys = {"gemini": self.GEMINI_API_KEY, "openai": self.OPENAI_API_KEY}
        chosen = (self.AI_PROVIDER or "").strip().lower()
        if chosen:
            # An explicit choice without its key means "no AI", never a silent switch of provider.
            return chosen if chosen in AI_PROVIDERS and keys[chosen] else ""
        if self.GEMINI_API_KEY:
            return "gemini"
        if self.OPENAI_API_KEY:
            return "openai"
        return ""

    def ai_model(self) -> str:
        """AI_MODEL, or the default model of the active provider."""
        provider = self.ai_provider()
        return self.AI_MODEL or DEFAULT_AI_MODELS.get(provider, "")

    @staticmethod
    def ensure_directories() -> None:
        """Create required runtime directories if they do not exist."""
        for directory in (DATA_DIR, UPLOADS_DIR, REPORTS_DIR, STATIC_DIR):
            directory.mkdir(parents=True, exist_ok=True)


settings = Settings()
