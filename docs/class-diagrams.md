# Class Diagrams & Design Patterns

## 1. Domain Services & Strategy Pattern

```mermaid
classDiagram
    class PresencePolicy {
        <<abstract>>
        +is_eligible(dwell_seconds: int, session_total_seconds: int) bool
    }

    class PercentagePresencePolicy {
        +threshold_ratio: float
        +is_eligible(dwell_seconds: int, session_total_seconds: int) bool
    }

    class FixedTimePresencePolicy {
        +required_seconds: int
        +is_eligible(dwell_seconds: int, session_total_seconds: int) bool
    }

    class TrackedPerson {
        +track_id: int
        +first_seen: datetime
        +last_seen: datetime
        +total_dwell_seconds: int
        +student_id: Optional~str~
        +update_presence(elapsed_seconds: int) void
    }

    class VisionTracker {
        +model_name: str
        +mode: str
        -_use_mock() bool
        -_decode_image(data: bytes) ndarray
        +is_video(filename: str) bool
        +detect_tracks(frame_bytes: bytes, filename: str) list~int~
        +detect_video_tracks(video_bytes: bytes, filename: str, sample_every_seconds: int) dict
        +count_photo_with_boxes(image_bytes: bytes, filename: str) dict
    }

    class AttendanceManager {
        +policy: PresencePolicy
        +tracker: VisionTracker
        +active_sessions: dict
        +process_frame(db, session_id, frame_bytes, filename, interval_seconds) dict
        +trigger_checkin(db, session_id, lecturer_id, ttl_seconds) dict
        +submit_checkin(db, token, student_id, full_name) dict
        +evaluate_attendance(db, session_id) list~dict~
        +stop_session(db, session_id) dict
        +export_to_csv(db, session_id) Path
        +export_to_xlsx(db, session_id) Path
    }

    PresencePolicy <|-- PercentagePresencePolicy
    PresencePolicy <|-- FixedTimePresencePolicy
    AttendanceManager o-- PresencePolicy
    AttendanceManager *-- VisionTracker
    AttendanceManager *-- TrackedPerson
```

---

## 2. Quiz, AI & WebSocket Managers

```mermaid
classDiagram
    class TimedTokenManager {
        +ttl: timedelta
        +build_token_record(session_id, question_id, lecturer_id, now) ActiveQuestionToken
        +is_valid(token_row, now) bool
    }

    class QuizSessionManager {
        +token_manager: TimedTokenManager
        +load_questions_from_excel(db, file_path, session_id) list~QuizQuestion~
        +trigger_question(db, session_id, question_id, lecturer_id) dict
        +get_token_question(db, token) dict
        +submit_answer(db, token, student_id, full_name, selected_option) dict
    }

    class AIServiceAgent {
        +parse_subtitle_transcript(raw_text: str) str
        +extract_transcript(filename: str, file_path: Path) tuple
        +summarize_lecture(db, filename, file_path, session_id, course_name, course_id) tuple
        +review_homework(db, repo_urls, session_id, student_id) list~HomeworkReview~
    }

    class ConnectionManager {
        +active_connections: dict
        +connect(websocket, session_id) void
        +disconnect(websocket, session_id) void
        +broadcast_event(session_id, event, data) void
    }

    QuizSessionManager *-- TimedTokenManager
    QuizSessionManager ..> AttendanceManager : links student track
```

---

## 2b. AI Client, Code Similarity & Upload Validation

`llm`, `code_similarity` and `uploads` are modules of functions; they are shown with the `<<module>>` stereotype next to the real classes they define.

```mermaid
classDiagram
    class LLM {
        <<dataclass>>
        +client: Any
        +model: str
        +provider: str
        +label: str
    }
    class llm {
        <<module>>
        +get_llm() LLM
        +chat(llm, what, **kwargs) Any
        +call_with_backoff(fn, what, sleep, attempts) T
    }
    class QuotaExhaustedError {
        +status_code: int = 429
    }
    class RubricCriterion {
        +score: float  [clamped 0-20]
        +feedback: str
    }
    class ReviewPayload {
        +criteria: dict~str, RubricCriterion~
        +overall_feedback: str
        +total_score: float
        +criteria_dict() dict
    }
    class llm_json {
        <<module>>
        +REVIEW_RESPONSE_FORMAT: dict
        +extract_json_object(text) dict
        +parse_review(text) ReviewPayload
    }
    class MockAPIError {
        +status_code: int
        +body: Any
    }
    class llm_mock {
        <<module>>
        +mock_llm() LLM
    }
    class code_similarity {
        <<module>>
        +LIKELY_COPY_THRESHOLD = 0.85
        +REVIEW_THRESHOLD = 0.70
        +normalize_tokens(source, filename) list~str~
        +similarity_matrix(corpora) list
        +similarity_tier(score) str
    }
    class ValidatedUpload {
        <<dataclass>>
        +filename: str
        +suffix: str
        +data: bytes
    }
    class uploads {
        <<module>>
        +read_validated(upload, allowed, label, media_needs) ValidatedUpload
        +check_image(data) void
        +check_media(data, suffix, need) void
        +check_xlsx(data) void
        +check_text(data, suffix) void
    }
    class tls {
        <<module>>
        +ssl_context() SSLContext
        +git_env(base) dict
    }

    llm ..> LLM : creates
    llm ..> QuotaExhaustedError : raises
    llm ..> tls : trusted CA
    llm_mock ..> LLM : creates (AI_MOCK)
    llm_mock ..> MockAPIError : raises
    ReviewPayload *-- RubricCriterion
    llm_json ..> ReviewPayload : validates
    AIServiceAgent ..> llm : chat()
    AIServiceAgent ..> llm_json : parse_review()
    AIServiceAgent ..> code_similarity : similarity_matrix()
    uploads ..> ValidatedUpload : returns
```

---

## 3. SQLAlchemy ORM Models

```mermaid
classDiagram
    class User {
        +user_id: str
        +full_name: str
        +role: str
        +password_hash: str
        +is_approved: bool
    }
    class Student {
        +student_id: str
        +full_name: str
    }
    class Course {
        +id: str
        +name: str
        +lecturer_id: str
    }
    class Enrollment {
        +id: int
        +student_id: str
        +course_id: str
        +status: str
    }
    class LectureSession {
        +id: str
        +course_name: str
        +course_id: str
        +total_detected: int
        +students_left_early: int
        +is_active: bool
    }
    class AttendanceRecord {
        +id: int
        +session_id: str
        +track_id: int
        +student_id: str
        +dwell_seconds: int
        +is_eligible: bool
    }
    class AttendanceCheckIn {
        +id: int
        +session_id: str
        +student_id: str
        +student_name: str
        +checked_in_at: datetime
    }
    class Poll {
        +id: str
        +session_id: str
        +prompt: str
        +is_open: bool
    }
    class ForumPost {
        +id: int
        +course_id: str
        +post_type: str
        +title: str
        +content: str
        +is_read: bool
    }
    class HomeworkReview {
        +id: int
        +repo_url: str
        +score: float
        +rubric_json: str
        +similarity_json: str  [tier, closest_peer]
        +analysis_mode: str  [llm / static_non_llm / llm_parse_error / llm_error]
        +ai_model: str
    }
    class ForumComment {
        +id: int
        +post_id: int
        +author_id: str
        +content: str
    }

    Course "1" --> "*" Enrollment
    Student "1" --> "*" Enrollment
    LectureSession "1" --> "*" AttendanceRecord
    LectureSession "1" --> "*" AttendanceCheckIn
    LectureSession "1" --> "*" Poll
    ForumPost "1" --> "*" ForumComment
```

---

## 4. Design Patterns Applied

1. **Strategy Pattern:** `PresencePolicy` (`PercentagePresencePolicy`, `FixedTimePresencePolicy`) decouples attendance eligibility rules from `AttendanceManager`.
2. **Singleton / Process-Scoped Manager:** Module-level `attendance_manager`, `quiz_manager`, `ai_service`, and `ws_manager` hold shared in-memory state within the single Uvicorn worker.
3. **Explicit, labelled fallbacks (never silent):** `VisionTracker` never invents a count: an unreadable image is a 400, and the mock detector runs only when YOLO cannot load *and* `ALLOW_MOCK_DETECTOR` is set, labelled `detector_mode: "mock"`. `AIServiceAgent` uses Gemini (`gemini-3.5-flash-lite`) and falls back to the Whisper API / `faster-whisper` for audio, or to explicitly labelled `[Non-LLM Static Analysis]`, `llm_parse_error`, `llm_error` or `Transcription Unavailable`.
6. **Adapter:** the `openai` SDK talks to Gemini through Google's OpenAI-compatible endpoint, so `get_llm()` switches providers (Gemini / OpenAI / test mock) without changing callers.
7. **Validate-then-process pipeline:** every upload router calls `uploads.read_validated()` before any service runs, so nothing is saved or posted for a rejected file.
4. **Observer (Pub/Sub) via WebSocket:** `ConnectionManager` broadcasts domain events (`QUIZ_UPDATE`, `POLL_UPDATE`, `FORUM_THREAD_NEW`, `FORUM_COMMENT_NEW`, `STUDENT_MESSAGE_NEW`, `ATTENDANCE_UPDATE`, `ATTENDANCE_DONE`, `SUMMARY_READY`) to subscribed browser clients.
5. **Service Layer Separation:** Routers handle HTTP/validation only and delegate persistence & business rules to `app/services/`.
