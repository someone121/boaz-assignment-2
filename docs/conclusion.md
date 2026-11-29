# Conclusion & Lessons Learned

## 1. Results Summary

**Loomed** is a single-process FastAPI + SQLite web application with a zero-build Tailwind / ES-module frontend. It covers the five classroom workflows **F1–F5**. Measurements are from 2026-11-29; details in [tools-report.md §4](tools-report.md#4-measurements-on-the-course-material-2026-11-29).

- **What works end to end:**
  - **F1 Attendance & quizzes:** YOLOv8n person counting on a class photo (with boxes), webcam / sampled-video tracking (ByteTrack), QR self check-in (`/checkin/{token}`), 5-minute `.xlsx` quizzes (`/s/{token}`) with a live chart, `.csv` + `.xlsx` exports. QR codes carry an address phones can reach: `start.ps1` detects the laptop's LAN address (or a Cloudflare tunnel), and the dashboard shows the exact URL under every QR with **Change address / Test**.
  - **F2 Course forum & suggestions:** live course threads and replies over WebSocket, the lecturer's private-message inbox, an offline `localStorage` queue.
  - **F3 Instant polls:** one-click polls with a live chart and closing.
  - **F4 Lecture summaries:** `.vtt` / `.srt` / `.txt` / `.md` parsing with timestamps; audio and video transcribed by Gemini (`gemini-3.5-flash-lite` via the OpenAI-compatible endpoint; Whisper API / `faster-whisper` as fallbacks); five-section summaries posted to the course forum. A live summary takes about 4–9 s.
  - **F5 Homework review:** shallow clone, 5-criterion rubric scored by the LLM (validated JSON; one retry; visible `llm_parse_error` / `llm_error` instead of silent fallbacks), cohort percentiles, and near-copy detection on normalized code (renaming identifiers no longer hides a copy: the renamed test pair scores 1.0, distinct repos ≤ 0.59). A live review takes about 1.5–7 s.
  - **Verification:** the `pytest` suite passes on the host and inside the Docker image (where the real-YOLO test runs too); `scripts/check_features.py` runs every feature end to end on invented TEST DATA in an isolated environment; a fresh clone builds and passes all tests.

- **Measured on the course material:**
  - **Class photo:** 15 of 36 people detected, with no false positives (precision 100%, recall 42%); the misses are the small back rows. 0.19 s per photo once warm (5.3 s for the very first). A 1280 px input finds 25 (not yet hand-checked).
  - **Docker:** 2.55 GB image, about 4 s from `docker compose up -d` to a healthy server.
  - **Tracking on a real clip:** not measured, because no recorded clip was available.

- **What remains limited, and why:**
  - **Head count in large halls:** YOLOv8n at 640 px misses distant students, so the photo count is a lower bound. QR self check-in is the reliable attendance source.
  - **No AI key:** without one (and without local `faster-whisper`), transcription reports `Transcription Unavailable` rather than inventing a transcript, and reviews use the labelled `[Non-LLM Static Analysis]`.
  - **Free-tier AI quota:** the free tier limits requests per model per day, so the live demo shows results pre-generated the day before (`promo/scripts/pregen.py`) plus one live call.
  - **Login:** auth state lives in `localStorage` without signed session cookies, which fits the trusted-LAN classroom scope. A public tunnel is refused while security defaults are in place.
  - **Out of scope:** a "late" attendance status, a gradebook, and more than one lecturer per course (see [SRS §1.3](SRS.md#13-out-of-scope--future-work)).

---

## 2. Demo Results — to be filled after the demo

> **The in-class demo has not happened yet.** Fill this section in right after it.

| Item | Result |
| :--- | :--- |
| Date and time | *to be filled after the demo* |
| Network used (classroom Wi-Fi / phone hotspot / Windows hotspot / tunnel) | *to be filled after the demo* |
| Laptop and phones used | *to be filled after the demo* |
| Photo count in class vs. hand count | *to be filled after the demo* |
| QR check-in: students checked in / students present; time from scan to row on the dashboard | *to be filled after the demo* |
| Poll and quiz: answers received, chart delay | *to be filled after the demo* |
| Live AI call (single-repo review or summary): time, result | *to be filled after the demo* |
| Fallbacks used (stored results, hotspot, …) and why | *to be filled after the demo* |
| What the audience asked or noticed | *to be filled after the demo* |

---

## 3. Lessons Learned (Vibe Coding vs. Find-and-Compose)

1. **Reuse proven libraries:** Composing `ultralytics` (YOLOv8n + ByteTrack), `openpyxl` / `pandas`, `ffmpeg`, `QRCode.js`, `Chart.js` and the `openai` SDK kept the codebase small and focused on domain boundaries (`PresencePolicy`, `TimedTokenManager`, `AIServiceAgent`).
2. **Contracts catch drift early:** `tests/test_frontend_contract.py` kept `static/js/api.js` and the FastAPI routes in sync. A line-ending bug in that same test only showed up on a fresh Windows clone, which is why the fresh-clone build is part of the audit.
3. **Never fabricate:** end-to-end testing with invented data found that an unreadable "photo" produced a confident fake head count. Now unreadable uploads get a 400, and the fake detector is allowed only explicitly and is labelled in the UI. Explicit states (`no_data`, `transcription_available: false`, `llm_parse_error`) are honest and testable.
4. **Measure the AI before designing the demo around it:** the larger model took minutes per call and hit a 20-requests-per-day free-tier limit. Flash-Lite answers in seconds; pre-generating results makes the demo independent of quota and latency.
5. **Test with realistic data, not just unit tests:** invented-data checks (renamed near-copies, Hebrew names, blurry and empty photos, wrong file types) found three real bugs that the unit tests missed.

---

## 4. Future Work

- Better head counts in large halls: a 1280 px input or tiled inference (25–28 detected instead of 15 in the test photo, still to be checked for false positives), or a larger YOLO model.
- Measure ByteTrack on a recorded classroom clip (unique tracks vs. people, ID switches).
- A "late" attendance status and a gradebook combining quiz and homework results.
- Signed HTTP-only session cookies / university SSO before any public deployment; restrict CORS.
- A background task queue (e.g. ARQ / Celery) so long recordings never block HTTP requests.
- A multi-worker Redis Pub/Sub adapter if scaling beyond a single classroom server is ever needed.
