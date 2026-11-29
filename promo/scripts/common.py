"""Shared paths and settings for the Loomed promo pipeline."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
PROMO_DIR = SCRIPTS_DIR.parent
REPO_DIR = PROMO_DIR.parent
ASSETS_DIR = SCRIPTS_DIR / "assets"
WORK_DIR = PROMO_DIR / ".work"          # gitignored scratch: throwaway DB, raw clips, frames
CLIPS_DIR = WORK_DIR / "clips"
OVERLAY_DIR = WORK_DIR / "overlays"
FRAMES_DIR = WORK_DIR / "frames"

PORT = int(os.getenv("LOOMED_PROMO_PORT", "8077"))
BASE_URL = f"http://localhost:{PORT}"
CONTAINER = "loomed-promo"
# Image built by `docker compose build` (service loomed-app). Older builds are named after the former service.
IMAGE_CANDIDATES = [os.getenv("LOOMED_PROMO_IMAGE", ""), "classroom-loomed-app", "classroom-smartclass-app"]



def _git_remote_url() -> str:
    """The project's repo URL from `git remote get-url origin`, as a plain https URL."""
    try:
        url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=REPO_DIR, capture_output=True,
                             text=True, check=True, timeout=15).stdout.strip()
    except Exception:
        return ""
    if url.startswith("git@"):
        host, _, path = url[4:].partition(":")
        url = f"https://{host}/{path}"
    return url.removesuffix(".git")


# Shown on the end card. Override with LOOMED_REPO_URL.
REPO_URL = os.getenv("LOOMED_REPO_URL") or _git_remote_url() or "https://github.com/your-org/loomed"

# Demo cast. All names are invented; IDs are obviously fake handles, not ID numbers.
LECTURER = {"id": "lecturer-ortega", "name": "Dr. Maya Ortega", "password": "promo-only-pass"}
COURSE_NAME = "Software Design Patterns"
SESSION_NAME = "Software Design Patterns"
PHONE_STUDENT = {"id": "stu-noa", "name": "Noa Bergman"}
STUDENTS = [
    PHONE_STUDENT,
    {"id": "stu-liam", "name": "Liam Okafor"},
    {"id": "stu-amara", "name": "Amara Lindqvist"},
    {"id": "stu-tomas", "name": "Tomás Reyes"},
    {"id": "stu-yuki", "name": "Yuki Tanabe"},
    {"id": "stu-dev", "name": "Dev Malhotra"},
    {"id": "stu-ines", "name": "Inês Carvalho"},
    {"id": "stu-omar", "name": "Omar Haddad"},
    {"id": "stu-lea", "name": "Léa Fontaine"},
    {"id": "stu-kofi", "name": "Kofi Mensah"},
    {"id": "stu-sara", "name": "Sara Kowalski"},
    {"id": "stu-ari", "name": "Ari Goldfarb"},
    {"id": "stu-mira", "name": "Mira Castellanos"},
    {"id": "stu-jonas", "name": "Jonas Weber"},
    {"id": "stu-priya", "name": "Priya Raman"},
    {"id": "stu-elan", "name": "Elan Brooks"},
    {"id": "stu-zara", "name": "Zara Nwosu"},
    {"id": "stu-felix", "name": "Felix Lindgren"},
    {"id": "stu-hana", "name": "Hana Sato"},
]

# Homework "submissions": organization-owned public design-pattern examples, so no individual's
# account or personal code appears in the video.
HOMEWORK_REPOS = [
    "https://github.com/RefactoringGuru/design-patterns-python",
    "https://github.com/RefactoringGuru/design-patterns-typescript",
    "https://github.com/RefactoringGuru/design-patterns-go",
    "https://github.com/RefactoringGuru/design-patterns-java",
]

# Coffee palette used by the app.
CREAM, CARAMEL, MOCHA, COFFEE = "#fff8f0", "#c08552", "#8c5a3c", "#4b2e2b"

FPS = 30
WIDTH, HEIGHT = 1920, 1080


def find_ffmpeg(name: str = "ffmpeg") -> str:
    """Locate ffmpeg/ffprobe on PATH or in the winget install folder."""
    found = shutil.which(name)
    if found:
        return found
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    for exe in winget.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"):
        return str(exe)
    raise SystemExit(f"{name} not found. Install it (e.g. `winget install Gyan.FFmpeg`) or put it on PATH.")
