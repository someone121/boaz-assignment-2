# Loomed promo video

| File | What it is |
|---|---|
| `loomed-promo.mp4` | Full promo, about 59 s, 1920×1080, H.264, 30 fps, no audio |
| `loomed-teaser.mp4` | 15 s cut |
| `loomed-poster.png` | Poster frame (the live quiz on laptop and phone) |

Every scene is a screen recording of the real app running in Docker. Nothing is mocked up.

## Regenerate (one command)

From the repository root:

```bash
python promo/scripts/build.py --llm      # real Gemini output in the summary and homework scenes
python promo/scripts/build.py            # the app's offline modes, no AI key needed
```

`--llm` reads the AI settings (`GEMINI_API_KEY`, optional `AI_PROVIDER` / `AI_MODEL`) from your shell or the repo's `.env`, the same way the app does. They are passed to Docker by name only, so a key is never written to a file, a command line or the output. Without a key, `--llm` stops with a message.

The build:

1. starts an isolated copy of the app in Docker (container `loomed-promo`, port 8077), with its database, uploads and reports in `promo/.work/`. Your real `data/smartclass.db` is never touched;
2. seeds demo data through the public API (`seed.py`, a few seconds);
3. **pre-generates the AI output** (`pregen.py`): the week-5 and week-6 lecture summaries and the four homework reviews, one at a time, inside the container. Live LLM calls can take minutes each, so this stage has a 30-minute limit and the recording never waits for them. Successful LLM results are cached in `promo/.work/pregen/`, so a rerun resumes and skips them (`--fresh-ai` calls the model again). If a repository or summary still fails after the app's retries, the build stops and names it; an `llm_error` is never recorded;
4. records each scene with Playwright (`record.py`). The summary and homework scenes submit the form as usual and show about 2.5 s of the "in progress" state; the request is then answered with the stored results from step 3;
5. renders the captions, frames and title/end cards (`overlays.py`);
6. edits everything with ffmpeg (`edit.py`) and stops the container.

Each stage can also be run on its own, in this order: `server.py --llm`, `seed.py`, `pregen.py --llm`, `record.py [scene ...] [--llm]`, `overlays.py`, `edit.py`, `server.py stop`.

**Free-tier quota.** Google's free tier limits requests per model per day (our key hit 20 per day on the optional `gemini-3.8-flash`; the default `gemini-3.5-flash-lite` has its own quota and answers in seconds). One `--llm` build makes 6 calls when nothing is cached, about 1 minute with Flash-Lite. When the quota is used up, Google's 429 reply says when it resets; the app stops at once with that message instead of retrying.

After a UI change, run the same command again. If you only changed captions, cuts or the cards, re-edit the existing clips instead (about 1 minute):

```bash
python promo/scripts/build.py --edit-only
```

### Requirements

- Docker running. The script uses the image from `docker compose build` (`classroom-loomed-app`), and builds it if it is missing. The image is needed because it contains the YOLOv8n weights for the class-photo scene.
- ffmpeg and ffprobe on PATH or installed with `winget install Gyan.FFmpeg`.
- The promo-only Python dependencies (Playwright, httpx, openpyxl) in the project venv. The app's own `requirements.txt` does not include them:
  ```bash
  pip install -r promo/requirements.txt
  python -m playwright install chromium
  ```
- Behind an HTTPS-intercepting proxy, point `PIP_CERT`, `REQUESTS_CA_BUNDLE` and `NODE_EXTRA_CA_CERTS` at `certs/extra-ca.crt`. Never disable TLS verification.

Optional environment variables: `LOOMED_PROMO_PORT` (default 8077), `LOOMED_PROMO_IMAGE`, `LOOMED_REPO_URL` (shown on the end card).

## Scripts

| Script | Role |
|---|---|
| `scripts/build.py` | Runs the whole pipeline |
| `scripts/common.py` | Paths, cast, palette, repo URL |
| `scripts/server.py` | `start` / `stop` the isolated Docker server |
| `scripts/seed.py` | Lecturer, course, 19 students, session, question bank, polls, forum threads, suggestions, check-ins |
| `scripts/pregen.py` | Lecture summaries and homework reviews made before recording (resumable; see step 3). Also fills a live demo server; see `DEMO.md` |
| `scripts/record.py` | One function per scene; logs timestamps (`marks`) for the editor |
| `scripts/overlays.py` | Captions, laptop window, phone outline, animated title and end cards (HTML in the app's Inter font and coffee palette) |
| `scripts/edit.py` | Cuts each scene at its marks, composites, crossfades, and extracts check frames to `.work/frames/` |
| `scripts/class_photo.py` | Draws the illustrated class photo |
| `scripts/assets/` | Sample lecture transcripts (`.vtt`) and the class photo |

To change a scene's timing, edit `MAIN_CUT` / `TEASER_CUT` in `edit.py`. Each segment is `(from_mark, offset, to_mark, offset, speed)`.

## Content notes

- All people are invented: names in `common.py`, and IDs are handles such as `stu-noa`, not ID numbers. The class photo is an original illustration, not a photo of real people. YOLO really detects 18 of its 19 figures.
- The homework scene reviews Refactoring.Guru's public design-pattern example repositories (Python, TypeScript, Go and Java). They are organisation-owned teaching examples, not student work.
- With `--llm`, the summary and the review table are real Gemini output, labelled with the provider and model (e.g. `gemini / gemini-3.5-flash-lite`). `record.py --llm` stops if any shown review is not an LLM review, or if the summary is the offline version.
- The end card shows this repository's `git remote get-url origin` (override with `LOOMED_REPO_URL`).
- No music, logos or footage from other sources are used.
