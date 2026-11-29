# Conclusion & Lessons Learned

## 1. Results Summary

**Loomed** was built and verified as a single-process FastAPI + SQLite + Zero-Build Tailwind/ES6 web application supporting all five core classroom workflows (**F1–F5**):

- **What Works End-to-End:**
  - **F1 Attendance & Quizzes:** Webcam/photo/sampled-video YOLO + ByteTrack tracking, single-photo person counting with bounding boxes, QR self check-in (`/checkin/{token}`), 5-minute timed `.xlsx` quizzes (`/s/{token}`), and dual `.csv` + `.xlsx` exports.
  - **F2 Course Forum & Suggestions:** Real-time WebSocket course threads/replies (`FORUM_THREAD_NEW`, `FORUM_COMMENT_NEW`), live lecturer private-message inbox (`STUDENT_MESSAGE_NEW`, mark-as-read), and `localStorage` offline queue.
  - **F3 Instant KISS Polls:** 1-click poll creation, live Chart.js updates, and `POST /api/poll/{id}/close`.
  - **F4 Lecture Summarizer:** `.vtt`/`.srt`/`.txt`/`.md` timestamped parsing, `ffmpeg` + Gemini audio transcription (`gemini-3.5-flash-lite` via the OpenAI-compatible endpoint, Whisper / `faster-whisper` as fallbacks) (with explicit `Transcription Unavailable` reporting), chunked 5-section summaries, and course forum publishing.
  - **F5 Homework Review:** Shallow `git clone --depth 1`, 5-criterion rubric scoring (LLM or `[Non-LLM Static Analysis]`), TF-IDF cosine similarity flagging, cohort percentiles, and student self-submission.
  - **Verification:** The automated `pytest` suite passes (`python -m pytest -q`; also inside the Docker image, where the real-YOLO test runs too), and `scripts/check_features.py` exercises every feature end to end on invented TEST DATA.

- **What Remains Simulated / Limited & Why:**
  - Without an AI key (`GEMINI_API_KEY` for the default `gemini-3.5-flash-lite`, or `OPENAI_API_KEY` as the alternative) and without local `faster-whisper`, audio/video transcription returns an explicit `Transcription Unavailable` status rather than fabricating a transcript, and homework review uses deterministic `[Non-LLM Static Analysis]` + local code similarity.
  - The live demo shows AI results pre-generated the day before (`promo/scripts/pregen.py`), with one live call; the free tier limits requests per model per day.
  - Auth state lives in `localStorage` without signed session cookies, matching the trusted-LAN classroom demo scope.

---

## 2. In-Class Demo Outcome

- **Demo Date & Environment:** **TODO:** Fill in date, LAN setup, and hardware used.
- **Observed Results:** **TODO:** Record attendance photo count accuracy, QR scan latency, poll/quiz responsiveness, and any fallback actions taken during the 10-minute demo.

---

## 3. Lessons Learned (Vibe Coding vs. Find-and-Compose)

1. **Reusing Proven Libraries Beats Custom Code:** Composing `ultralytics` (YOLOv8n + ByteTrack), `openpyxl`/`pandas`, `ffmpeg`, `QRCode.js`, and `Chart.js` kept the codebase small and focused on domain boundaries (`PresencePolicy`, `TimedTokenManager`, `AIServiceAgent`).
2. **Design Contracts Catch Drift Early:** Maintaining `tests/test_frontend_contract.py` prevented broken links between `static/js/api.js` and FastAPI routes as features evolved.
3. **Explicit Fallbacks Beat Silent Placeholders:** Replacing fake demo numbers and silent stub transcripts with `no_data: true` and `transcription_available: false` made system behavior honest and testable.

---

## 4. Future Work

- Signed HTTP-only session cookies / university SSO integration for production deployment.
- Background task queue (e.g. Celery/ARQ) for long video transcription so large `.mp4` uploads never block HTTP requests.
- Multi-worker Redis Pub/Sub adapter if horizontal scaling beyond a single classroom server is ever needed.
