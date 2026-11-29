# Technical Tools Evaluation Report

This report evaluates the tools and libraries selected for **Loomed**, compares them against alternatives, and records practical verification results.

---

## 1. Selected Tools & Practical Validation

| Tool / Library | Purpose | Alternatives Considered | Why Chosen | Tested in Real Life |
| :--- | :--- | :--- | :--- | :--- |
| **Ultralytics YOLOv8n** | Person detection (`classes=[0]`) in classroom photos, webcam frames, and sampled video | YOLOv5, MediaPipe Pose, Haar Cascades | Fast CPU inference, clean Python API, built-in tracker hooks, pre-cached `yolov8n.pt` in Docker. | Tested in Docker image build (`YOLO('yolov8n.pt')`) and mock-isolated unit tests; **TODO:** record exact person count & latency (ms) on the course sample classroom photo. |
| **ByteTrack** | Multi-object tracking across frames (`track_id`) | DeepSORT, SORT | Associates low-confidence detections without heavy GPU Re-ID embeddings. | Verified frame-to-frame dwell accumulation in `AttendanceManager` tests; **TODO:** measure ID-switch rate on a 2-minute classroom clip. |
| **OpenCV (`opencv-python-headless`)** | Image decoding, video frame sampling (`VideoCapture`), bounding-box drawing | Pillow, FFmpeg-python, MoviePy | Lightweight headless wheel for Linux containers; decodes both images and video streams. | Verified photo bounding-box annotation and video sampling pipeline in `tests/test_phase1_features.py`. |
| **FastAPI + Uvicorn** | Async REST API, WebSockets, OpenAPI `/docs`, static file serving | Flask, Django, Express.js | Native async WebSocket support, Pydantic v2 validation, automatic Swagger UI, zero boilerplate. | Verified by the full `pytest` integration/contract suite (well under a minute) and the end-to-end feature checks in `scripts/check_features.py`. |
| **SQLite + SQLAlchemy 2.0** | Embedded ACID database (`data/smartclass.db`) with WAL mode | PostgreSQL, MongoDB, JSON files | Zero external DB server needed for 10-minute demo; WAL + `busy_timeout=5000` handles concurrent student bursts. | Verified 20 concurrent quiz submissions via `ThreadPoolExecutor` in `tests/test_api_integration.py` without table locks. |
| **Native WebSockets (`ws_manager.py`)** | Real-time quiz, poll, attendance, forum, and message broadcasts | Socket.IO, SSE, HTTP polling | Built into FastAPI and every modern browser; zero extra JS client bundle. | Verified `QUIZ_UPDATE`, `POLL_UPDATE`, `ATTENDANCE_DONE`, `FORUM_THREAD_NEW`, `FORUM_COMMENT_NEW`, `STUDENT_MESSAGE_NEW` in `pytest`. |
| **Tailwind CSS (Play CDN)** | Responsive desktop/mobile UI styling | React + Vite, Bootstrap, plain CSS | Zero build step (`package.json`-free), rapid iteration, consistent custom coffee/cream theme. | Verified across `login.html`, `lecturer_dashboard.html`, `student_dashboard.html`, `forum.html`. |
| **Chart.js & QRCode.js** | Live poll/quiz bar charts & projector QR codes | D3.js, ApexCharts, server-side `qrcode` | Tiny CDN scripts; client-side QR generation uses `window.location.origin` automatically for LAN IPs. | Verified QR URL generation (`/s/{token}`, `/checkin/{token}`) and chart data updates in browser. |
| **Google Gemini (`gemini-3.5-flash-lite`) via the `openai` SDK** | Default AI provider: audio transcription, lecture summaries, rubric-based code review | `gemini-3.8-flash` (optional), OpenAI GPT-4o-mini + Whisper, Claude API, local Llama/Mistral | One model handles audio, summaries and reviews; called through Gemini's OpenAI-compatibility endpoint, so the code keeps the `openai` SDK and OpenAI stays a config switch. Flash-Lite answers in seconds and has its own free-tier quota (§3.4). | Unit tests with a fake client (`tests/test_ai_provider.py`, `tests/test_llm_review.py`), live smoke tests of both Gemini models (§3.3), and the promo build (§3.3). |
| **OpenAI GPT-4o-mini & Whisper API** (optional) | Alternative provider (`AI_PROVIDER=openai`) | Gemini | Same code path; Whisper (`whisper-1`) for audio. | Covered by provider-selection tests; not used live in this project. |
| **faster-whisper + ffmpeg** | Local CPU audio extraction & transcription when no API key is set | OpenAI Whisper PyTorch, Vosk | `ffmpeg` extracts 16 kHz mono WAV; `faster-whisper` (`tiny`/`base` int8) runs on CPU without GPU. | `ffmpeg` is baked into `Dockerfile`; **TODO:** measure CPU transcription time for a 5-minute `.mp4` inside Docker. |
| **pandas + openpyxl** | Excel `.xlsx` quiz bank parsing and `.csv`/`.xlsx` attendance export | Python `csv` module only | Reads lecturer `.xlsx` sheets cleanly and writes both `.csv` and formatted `.xlsx` attendance sheets. | Verified `.xlsx` quiz import and `.csv`/`.xlsx` export column schemas in `pytest`. |
| **Docker & Docker Compose** | Reproducible container packaging (`python:3.11-slim`, CPU PyTorch) | Bare-metal `venv` only | Isolates `libgl1`, `libglib2.0-0`, `ffmpeg`, and pre-cached YOLO weights across Windows/macOS/Linux. | `Dockerfile` and `docker-compose.yml` configured; **TODO:** record final image size (`docker images`) and cold-start time. |

---

## 2. Rejected Alternatives

| Rejected Tool | Why Evaluated | Why Rejected |
| :--- | :--- | :--- |
| **Face Recognition (FaceNet / ArcFace / `dlib`)** | Direct student identification from classroom video | Raises privacy concerns (biometric data), requires pre-registered face photos, and `dlib` C++ compilation bloats Docker builds. Replaced by anonymous ByteTrack + QR self check-in/quiz linking. |
| **React + Vite / Webpack** | Component-based SPA frontend | Adds Node.js toolchain, `node_modules`, and build steps that violate the KISS zero-build constraint. |
| **Socket.IO** | Real-time rooms and auto-reconnect | Requires custom protocol framing and an extra client/server dependency; native WebSocket + 15-line reconnect wrapper suffices. |
| **Firebase / Supabase** | Hosted auth, real-time DB, and storage | Requires external cloud accounts, internet dependency, and breaks offline/LAN-only classroom demo resilience. |

---

## 3. AI Provider: Gemini vs OpenAI

### 3.1 Comparison

| | Google Gemini (default) | OpenAI (optional) |
| :--- | :--- | :--- |
| Configuration | `GEMINI_API_KEY` (+ optional `AI_MODEL`, default `gemini-3.5-flash-lite`; `gemini-3.8-flash` optional) | `AI_PROVIDER=openai`, `OPENAI_API_KEY` (default model `gpt-4o-mini`) |
| Client | `openai` SDK with `base_url=https://generativelanguage.googleapis.com/v1beta/openai/` | `openai` SDK, default endpoint |
| Audio transcription | The same chat model: ffmpeg extracts 16 kHz mono WAV, 5-minute chunks are sent as `input_audio`, timestamps are shifted to lecture time | Separate `whisper-1` endpoint (`/audio/transcriptions`) |
| Structured output | `json_schema` response format is documented; the compatibility layer is in beta and silently ignores unsupported parameters | `json_schema` / `json_object` supported |
| Rate limits | Per-key quotas (stricter on the free tier) | Per-account tiers |

### 3.2 Why Gemini

1. **One model for everything.** Gemini accepts audio in chat completions, so transcription, summaries and reviews use one provider and one key. OpenAI needs Whisper as a second model and endpoint.
2. **No SDK lock-in.** The OpenAI-compatibility endpoint means the code is unchanged apart from `base_url` and the key. Switching back is one setting (`AI_PROVIDER=openai`).
3. **Cost for a student project.** Google AI Studio keys come with a free tier, which is enough for a course demo. Check current quotas before relying on it.

What we do about the trade-offs:

- **Unreliable JSON** (unsupported parameters are dropped silently): we send `json_schema` *and* say "Return ONLY a JSON object, no markdown" in the prompt. The parser strips ``` fences, takes the outermost `{...}` and validates it with Pydantic, clamping scores to 0-20. If it fails, the model is asked once more for only the JSON. If that fails too, the review keeps the static result with `analysis_mode: "llm_parse_error"`. The UI shows it in red and the raw reply is logged (first 500 characters).
- **Rate limits (429) and overload (503):** each call retries with exponential backoff (about 1s, 2s, 4s; it honours `Retry-After`), up to 4 attempts. Homework reviews run one after another.
- **TLS behind a proxy:** the extra CA (`certs/extra-ca.crt`, or `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE`) is added to the certifi roots for the AI client and `git clone`. Verification is never turned off.

### 3.3 Live measurements

All runs were on 2026-11-29 through the compatibility endpoint, on one free-tier key, from a network behind a TLS-inspecting proxy (extra CA from `certs/extra-ca.crt`). Times are wall-clock per call. The inputs were the same for both models:

- **Summary:** `week-6-strategy-pattern.vtt` (7 cues, 710 characters, one chunk).
- **Review:** `RefactoringGuru/design-patterns-python` (54 files, 3,507 LOC; the clone takes about 2 s and is not included in the times).
- **Transcription:** an 87 s synthetic lecture clip (Windows text-to-speech, WAV, one chunk).

**Smoke test, same three calls on each model:**

| Call | `gemini-3.8-flash` | `gemini-3.5-flash-lite` (default) |
| :--- | :--- | :--- |
| Lecture summary | 89.7 s, including two HTTP 503 replies retried by the backoff | **8.8 s** |
| Homework review | 125.1 s, score 84/100 | **6.8 s**, score 74/100 |
| Review JSON parsed on the first try | Yes | Yes |
| Transcription | 33.0 s, 18 timestamped lines | **6.6 s**, 18 timestamped lines |

Both summaries had all five headings and used the real cue times (`00:00:04` to `00:31:00`). Both transcripts were near-verbatim. Both reviews scored `tests` low because the repository has no test suite.

**Speed check, no retries, hard client timeout:**

| Call | `gemini-3.8-flash` | `gemini-3.5-flash-lite` |
| :--- | :--- | :--- |
| HTTPS round trip (`GET /models`) | 0.3–0.4 s | 0.3 s |
| "Reply with OK" | over 20 s (timed out), then HTTP 429 | 3.7 s |
| One review | over 40 s (timed out), then HTTP 429 | 2.1 s (JSON parsed) |

The HTTPS round trip is fast and Flash-Lite answers in seconds over the same connection. So the slow `gemini-3.8-flash` calls were queueing and quota on Google's side, not the network or the proxy.

**`gemini-3.8-flash` later in the same day:**

- Summaries took up to 260 s, and reviews 2–4.5 min each. One review got a dropped connection (`APIConnectionError`), which is now retried.
- Four sequential reviews took 8.5 min.
- Then every call returned HTTP 429 `RESOURCE_EXHAUSTED`. Quota `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, **limit 20 requests per day for `gemini-3.8-flash`**; Google's reply said it would reset in about 22.7 h. The quota is counted per model, and Flash-Lite kept working.

**Promo build with `gemini-3.5-flash-lite`:**

`promo/scripts/pregen.py --llm` ran 6 calls, one after another, in **52 s** in total:

- **Summaries:** week 5 took 5 s and week 6 took 6 s.
- **Reviews** (the four Refactoring.Guru repositories, including the clone):
  - Python: 3 s, 74/100.
  - TypeScript: 8 s, 78/100.
  - Go: 11 s, 73/100. It got one HTTP 503, which the backoff retried after 1.1 s.
  - Java: 10 s, 72/100.
- **JSON:** all four parsed.

The same four reviews on `gemini-3.8-flash` had taken 8.5 min, and one of them failed with a dropped connection.

### 3.4 Why Flash-Lite is the default

- **Speed for a live classroom.** A summary, a review or a minute of audio takes seconds instead of minutes. A one-repository review can run live in front of the class (see `DEMO.md`), and a 20-repository cohort finishes in a couple of minutes instead of about an hour.
- **Quota.** The free tier allowed only 20 `gemini-3.8-flash` requests per day on our key. Preparing one demo (2 summaries + 4 reviews, with retries) plus testing used that up within a day. Flash-Lite has its own per-model quota and kept working when `gemini-3.8-flash` was exhausted.
- **Good enough output.** On the same inputs, Flash-Lite produced the same summary structure and timeline, a comparable rubric review (74 vs 84 / 100, same weakness found), and the same transcript. Its review JSON also parsed on the first try.

`gemini-3.8-flash` remains an option (`AI_MODEL=gemini-3.8-flash`) for higher-quality feedback when time and quota allow, for example a paid key or reviews generated the day before.

When the quota is used up, the app does not retry a 429 whose reset is hours away. It fails at once with Google's quota name, limit and reset time, and the summary or review shows the failure (`llm_error`).
