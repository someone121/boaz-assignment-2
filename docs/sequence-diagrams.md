# Sequence Diagrams

## 1. Attendance via Photo / Webcam Frame / Video

```mermaid
sequenceDiagram
    actor Lecturer
    participant UI as "lecturer_dashboard.html"
    participant API as "routers/attendance.py"
    participant Up as "uploads.read_validated()"
    participant Mgr as "AttendanceManager"
    participant CV as "VisionTracker (YOLO+ByteTrack)"
    participant DB as "SQLite"

    Lecturer->>UI: Start Webcam / Upload Video or Photo
    UI->>API: POST /api/attendance/frame (session_id, file)
    API->>Up: allowlist (.jpg .jpeg .png .webp .mp4 .mov .avi), size, content
    alt Wrong type / too large / unreadable
        Up-->>UI: 415 or 400 ("Invalid or unreadable image"), nothing processed
    else Valid
        API->>Mgr: process_frame(db, session_id, bytes)
        Mgr->>CV: detect_tracks() or detect_video_tracks()
        Note over CV: YOLO not loadable: 503, unless ALLOW_MOCK_DETECTOR (detector_mode "mock")
        CV-->>Mgr: track_ids / appearance counts
        Mgr->>DB: Upsert AttendanceRecord (dwell_seconds, is_eligible)
        API-->>UI: {detected_count, detector_mode}
    end
```

---

## 2. Student QR Self Check-In

```mermaid
sequenceDiagram
    actor Lecturer
    actor Student
    participant LUI as "lecturer.js"
    participant SUI as "student.js"
    participant API as "routers/attendance.py"
    participant WS as "ws_manager"
    participant DB as "SQLite"

    Lecturer->>LUI: Click "Show Check-In QR"
    LUI->>API: POST /api/attendance/checkin/trigger
    API->>DB: Insert ActiveCheckInToken (300s TTL)
    API-->>LUI: {token, qr_path: /checkin/{token}}
    Student->>SUI: Scan QR -> open /checkin/{token}
    SUI->>API: GET /api/attendance/checkin/{token}
    API-->>SUI: {course_name, seconds_remaining}
    Student->>SUI: Tap "I'm Here"
    SUI->>API: POST /api/attendance/checkin/submit
    API->>DB: Insert AttendanceCheckIn
    API->>WS: broadcast_event("ATTENDANCE_UPDATE")
    WS-->>LUI: Refresh live attendance table
```

---

## 3. Quiz Trigger, Scan, Submit & Live Chart Update

```mermaid
sequenceDiagram
    actor Lecturer
    actor Student
    participant LUI as "lecturer.js"
    participant SUI as "student.js"
    participant API as "routers/quiz.py"
    participant Mgr as "QuizSessionManager"
    participant WS as "ws_manager"
    participant DB as "SQLite"

    Lecturer->>LUI: Click "Launch Next Question"
    LUI->>API: POST /api/quiz/trigger
    API->>Mgr: trigger_question()
    Mgr->>DB: Save ActiveQuestionToken (expires_at = now + 300s)
    API-->>LUI: {token, qr_path: /s/{token}, remaining_questions}
    Student->>SUI: Scan QR -> /s/{token}
    SUI->>API: GET /api/quiz/token/{token}
    API-->>SUI: Question + options (or 410 Gone if expired)
    Student->>SUI: Select option & Submit
    SUI->>API: POST /api/quiz/submit
    API->>Mgr: submit_answer() (403 if > 300s)
    Mgr->>DB: Save QuizSubmission + link AttendanceRecord
    API->>WS: broadcast_event("QUIZ_UPDATE", counts)
    WS-->>LUI: Update Chart.js bars live
```

---

## 4. Instant Poll: Create, Vote & Close

```mermaid
sequenceDiagram
    actor Lecturer
    actor Student
    participant LUI as "lecturer.js"
    participant SUI as "student.js"
    participant API as "routers/polls.py"
    participant WS as "ws_manager"
    participant DB as "SQLite"

    Lecturer->>LUI: Broadcast Poll
    LUI->>API: POST /api/poll/create
    API->>DB: Insert Poll (is_open=True)
    API->>WS: broadcast_event("POLL_UPDATE")
    WS-->>SUI: Render 1-tap poll buttons
    Student->>SUI: Tap option
    SUI->>API: POST /api/poll/vote
    API->>DB: Insert PollVote
    API->>WS: broadcast_event("POLL_UPDATE", results)
    WS-->>LUI: Update Poll Chart.js
    Lecturer->>LUI: Click "Close Poll"
    LUI->>API: POST /api/poll/{id}/close
    API->>DB: Set is_open=False
    API->>WS: broadcast_event("POLL_UPDATE", is_open=False)
    WS-->>SUI: Disable buttons & show "Poll Closed"
```

---

## 5. Lecture Summary (Upload, Transcribe, Summarize & Forum)

```mermaid
sequenceDiagram
    actor Lecturer
    participant LUI as "lecturer.js"
    participant API as "routers/ai.py"
    participant Up as "uploads.read_validated()"
    participant AI as "AIServiceAgent"
    participant LLM as "llm.chat() (Gemini flash-lite)"
    participant WS as "ws_manager"
    participant DB as "SQLite"

    Lecturer->>LUI: Upload .vtt / .srt / .txt / .md / .mp4 / .m4a / .mp3 / .wav
    LUI->>API: POST /api/ai/summarize-lecture
    API->>Up: allowlist, size, content (subtitles need "-->", media needs an audio track)
    alt Rejected
        Up-->>LUI: 415 / 400 with a clear message (nothing saved, nothing posted)
    else Valid
        API->>AI: summarize_lecture() [in a worker thread]
        AI->>AI: Parse subtitles, or ffmpeg -> 5-min WAV chunks
        AI->>LLM: input_audio chunks -> timestamped transcript (fallbacks: Whisper API, faster-whisper)
        AI->>LLM: 5-section Markdown summary (backoff on 429/503)
        LLM-->>AI: summary, or failure -> visible "AI summary failed" + offline summary
        AI->>DB: Save LectureSummary + ForumPost
    end
    API->>WS: broadcast_event("SUMMARY_READY")
    API->>WS: broadcast_event("FORUM_THREAD_NEW" or "NEW_FORUM_POST")
    WS-->>LUI: Render formatted summary
```

---

## 6. Homework Review with Cohort Comparison

```mermaid
sequenceDiagram
    actor Lecturer
    participant LUI as "lecturer.js"
    participant API as "routers/ai.py"
    participant AI as "AIServiceAgent"
    participant Git as "GitHub (git clone --depth 1)"
    participant LLM as "llm.chat() + llm_json.parse_review()"
    participant Sim as "code_similarity"
    participant DB as "SQLite"

    Lecturer->>LUI: Submit repo URLs
    LUI->>API: POST /api/ai/review-homework
    API->>AI: review_homework(repo_urls)
    loop each repo, one at a time
        AI->>Git: Shallow clone into TempDir
        Git-->>AI: README, file tree, source code
        AI->>LLM: rubric prompt + json_schema
        LLM-->>AI: validated ReviewPayload (one retry), else llm_parse_error / llm_error + static scores
    end
    AI->>Sim: similarity_matrix(normalized code)
    Sim-->>AI: scores -> tier likely_copy (>= 0.85) / review (0.70-0.85) / none
    AI->>AI: Cohort percentiles
    AI->>DB: Persist HomeworkReview rows (analysis_mode, ai_model, similarity tier)
    API-->>LUI: Cohort table, model label, red/amber similarity badges
```

---

## 7. Real-Time Course Forum Post & Offline Queue

```mermaid
sequenceDiagram
    actor Student
    participant FUI as "forum.js"
    participant LS as "localStorage Queue"
    participant API as "routers/forum.py"
    participant WS as "ws_manager"
    participant DB as "SQLite"

    Student->>FUI: Submit thread or reply
    alt Online
        FUI->>API: POST /api/courses/{id}/posts
        API->>DB: Insert ForumPost
        API->>WS: broadcast_event("FORUM_THREAD_NEW")
        WS-->>FUI: Prepend thread live on peers
    else Offline
        FUI->>LS: Save pending item & show "Queued (offline)"
        Note over FUI,LS: On window "online" or WS reconnect
        FUI->>API: Flush queued item
    end
```
