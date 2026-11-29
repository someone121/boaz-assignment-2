"""Regenerate the whole Loomed promo in one command.

    python promo/scripts/build.py --llm        # server -> seed -> pregen -> record -> overlays -> edit, real LLM output
    python promo/scripts/build.py --llm --fresh-ai  # same, but call the model again instead of reusing cached results
    python promo/scripts/build.py              # same, with the app's offline (non-LLM) summary and review
    python promo/scripts/build.py --edit-only  # re-edit existing clips (e.g. after changing captions)

--llm reads the AI settings (GEMINI_API_KEY by default) from the environment or .env and stops if no key is set.

Needs Docker (running), ffmpeg/ffprobe, and Playwright Chromium in the project venv.
"""

from __future__ import annotations

import shutil
import sys
import time

import class_photo
import edit
import overlays
import pregen
import record
import seed
import server
from common import ASSETS_DIR, CLIPS_DIR


def main() -> None:
    started = time.monotonic()
    if "--edit-only" not in sys.argv:
        if not (ASSETS_DIR / "class-photo.jpg").exists():
            class_photo.main()
        llm = "--llm" in sys.argv
        server.start(llm=llm)
        try:
            seed.main()
            pregen.main(llm=llm, fresh="--fresh-ai" in sys.argv)  # slow AI calls happen here, not on camera
            shutil.rmtree(CLIPS_DIR, ignore_errors=True)
            record.main([], require_llm=llm)
        finally:
            server.stop()
    overlays.render()
    edit.main()
    print(f"Done in {time.monotonic() - started:.0f}s")


if __name__ == "__main__":
    main()
