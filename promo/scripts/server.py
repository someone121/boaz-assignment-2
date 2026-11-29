"""Start/stop an isolated Loomed server in Docker for recording.

The container mounts the current app/ and static/ code, but its database, uploads and
reports live in promo/.work/, so the real data/smartclass.db is never touched.
Docker is used (rather than the host venv) because the image ships YOLOv8n weights,
which the class-photo scene needs for real bounding boxes.

    python promo/scripts/server.py start|stop [--llm]

With --llm the container gets the AI settings (AI_PROVIDER, GEMINI_API_KEY, AI_MODEL,
OPENAI_API_KEY) from the environment or the repo's .env, resolved by the app's own rules
(Gemini by default). They are passed to Docker by name only, so a key never appears in a
file, in a command line, or in this script's output.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

from common import BASE_URL, CONTAINER, IMAGE_CANDIDATES, LECTURER, PORT, REPO_DIR, WORK_DIR


def _docker(*args: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], check=check, text=True, capture_output=capture, timeout=600)


def _pick_image() -> str:
    for image in IMAGE_CANDIDATES:
        if image and _docker("image", "inspect", image, check=False, capture=True).returncode == 0:
            return image
    print("No Loomed image found; building it with `docker compose build` (first time takes a while)...")
    subprocess.run(["docker", "compose", "build"], cwd=REPO_DIR, check=True, timeout=3600)
    return "classroom-loomed-app"


def _ai_settings() -> tuple[dict[str, str], str, str]:
    """The four AI variables plus the provider/model the app will use. Values are never printed."""
    sys.path.insert(0, str(REPO_DIR))
    from app.config import AI_ENV_NAMES, settings  # same .env/environment rules as the app

    values = {name: getattr(settings, name) for name in AI_ENV_NAMES}
    return values, settings.ai_provider(), settings.ai_model()


def stop() -> None:
    _docker("rm", "-f", CONTAINER, check=False, capture=True)


def start(llm: bool = False) -> None:
    container_env = dict(os.environ)
    ai_values, provider, model = _ai_settings()
    if llm and not provider:
        raise SystemExit(
            "--llm needs an AI key: set GEMINI_API_KEY (or AI_PROVIDER=openai with OPENAI_API_KEY) "
            "in .env in the repo root (gitignored) or in your shell, then run the build again."
        )
    # Offline recordings get no AI settings at all, so the app uses its fallbacks.
    for name, value in ai_values.items():
        container_env[name] = value if llm else ""
    stop()
    for sub in ("data", "uploads", "reports"):
        target = WORK_DIR / sub
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)

    image = _pick_image()
    mounts = {
        REPO_DIR / "app": "/app/app",
        REPO_DIR / "static": "/app/static",
        WORK_DIR / "data": "/app/data",
        WORK_DIR / "uploads": "/app/uploads",
        WORK_DIR / "reports": "/app/reports",
        # pregen.py runs inside the container: its script/assets and its resumable result cache.
        REPO_DIR / "promo" / "scripts": "/promo/scripts",
        WORK_DIR / "pregen": "/promo/pregen",
    }
    (WORK_DIR / "pregen").mkdir(parents=True, exist_ok=True)
    args = ["run", "-d", "--name", CONTAINER, "-p", f"{PORT}:8000"]
    for host, guest in mounts.items():
        args += ["-v", f"{host}:{guest}"]
    env = {
        "DATABASE_URL": "sqlite:///./data/promo.db",
        "PUBLIC_BASE_URL": "",
        "DEFAULT_LECTURER_ID": LECTURER["id"],
        "DEFAULT_LECTURER_NAME": LECTURER["name"],
        "DEFAULT_LECTURER_PASSWORD": LECTURER["password"],
    }
    for name, value in env.items():
        args += ["-e", f"{name}={value}"]
    # By name only: Docker copies each value from this process's environment.
    for name in ai_values:
        args += ["-e", name]
    subprocess.run(["docker", *args, image], check=True, text=True, capture_output=True,
                   timeout=600, env=container_env)

    deadline = time.time() + 120
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=3) as res:
                body = json.load(res)
                mode = f"LLM mode: {provider} / {model}" if llm else "offline mode"
                print(f"Server up at {BASE_URL} ({image}, {mode}): {body}")
                return
        except Exception:
            time.sleep(1)
    logs = _docker("logs", "--tail", "40", CONTAINER, check=False, capture=True)
    raise SystemExit(f"Server did not become healthy.\n{logs.stdout}{logs.stderr}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "stop":
        stop()
    else:
        start(llm="--llm" in sys.argv)
