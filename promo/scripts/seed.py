"""Seed realistic demo data into the promo server through its public REST API.

Creates a lecturer, a course with enrolled students (invented names), a live session,
an Excel question bank, an earlier poll, forum threads with replies, an earlier AI lecture
summary, student suggestions and a few QR check-ins. Writes the ids the recorder needs to
promo/.work/seed.json.

    python promo/scripts/seed.py
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from openpyxl import Workbook

from common import ASSETS_DIR, BASE_URL, COURSE_NAME, LECTURER, PHONE_STUDENT, SESSION_NAME, STUDENTS, WORK_DIR

QUESTIONS = [
    ("Which pattern lets you swap an algorithm at runtime?", "Singleton", "Strategy", "Adapter", "Facade", "B"),
    ("What does the Observer pattern decouple?", "Subject from its listeners", "UI from CSS", "Tests from code", "Data from schema", "A"),
    ("Which SOLID principle says 'open for extension, closed for modification'?", "SRP", "LSP", "OCP", "DIP", "C"),
    ("A Factory Method mainly hides…", "Object creation", "Logging", "Threading", "Persistence", "A"),
    ("Which pattern wraps an incompatible interface?", "Decorator", "Adapter", "Command", "State", "B"),
]

THREADS = [
    ("stu-amara", "Strategy vs. State: what's the real difference?",
     "Both swap behavior behind an interface. Is the difference just who decides when to switch?",
     [("stu-liam", "State objects usually switch themselves; with Strategy the client picks."),
      (LECTURER["id"], "Exactly. We'll compare both side by side on Thursday.")]),
    (LECTURER["id"], "Homework 3 is out: refactor the discount module",
     "Turn each discount rule into a Strategy and add boundary tests. Due next Sunday 23:59.",
     [("stu-yuki", "Can we use dataclasses for the strategies?"),
      (LECTURER["id"], "Yes, as long as each one has its own tests.")]),
    ("stu-dev", "Study group for the midterm?",
     "Anyone up for a session in the library on Tuesday after class?",
     [("stu-ines", "I'm in! Room 2.14 is usually free."), ("stu-omar", "Count me in too.")]),
]

SUGGESTIONS = [
    ("stu-lea", "Could you post the slide deck before class? It helps me follow along."),
    ("stu-kofi", "The live polls are great. Maybe one at the end of every topic?"),
]


def _ok(res: httpx.Response) -> dict | list:
    if res.status_code >= 400:
        raise SystemExit(f"{res.request.method} {res.request.url} -> {res.status_code}: {res.text[:300]}")
    return res.json()


def build_question_bank(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(["Question", "Option A", "Option B", "Option C", "Option D", "Correct"])
    for row in QUESTIONS:
        ws.append(list(row))
    wb.save(path)


def main() -> dict:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=BASE_URL, timeout=60) as c:
        lecturer = _ok(c.post("/api/auth/login", json={
            "id_number": LECTURER["id"], "password": LECTURER["password"], "role": "lecturer"}))

        course = _ok(c.post("/api/courses", json={"name": COURSE_NAME, "lecturer_id": LECTURER["id"]}))
        course_id = course["id"]

        for s in STUDENTS:
            _ok(c.post("/api/auth/login", json={"id_number": s["id"], "full_name": s["name"], "role": "student"}))
            _ok(c.post("/api/enroll", json={"student_id": s["id"], "course_id": course_id}))
            _ok(c.post("/api/enroll/approve", json={"student_id": s["id"], "course_id": course_id}))
        # Two pending requests so the enrollments badge is not empty.
        for s in STUDENTS[-2:]:
            other = next(cr for cr in _ok(c.get("/api/courses")) if cr["name"].startswith("Object-Oriented"))
            _ok(c.post("/api/enroll", json={"student_id": s["id"], "course_id": other["id"]}))

        session = _ok(c.post("/api/session/start", json={
            "course_name": SESSION_NAME, "course_id": course_id, "lecturer_id": LECTURER["id"]}))
        session_id = session["id"]

        bank = WORK_DIR / "design-patterns-quiz.xlsx"
        build_question_bank(bank)
        with bank.open("rb") as fh:
            _ok(c.post("/api/quiz/upload-excel", data={"session_id": session_id},
                       files={"file": (bank.name, fh, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}))

        # An earlier poll (closed) so the poll chart is not empty when the dashboard opens.
        poll = _ok(c.post("/api/poll/create", json={
            "session_id": session_id, "prompt": "How confident are you with the Observer pattern?",
            "option_1": "Very", "option_2": "Mostly", "option_3": "A little", "option_4": "Lost"}))
        for s, opt in zip(STUDENTS[1:], ["Very", "Mostly", "Mostly", "Very", "A little", "Mostly", "Very", "Mostly", "A little"]):
            _ok(c.post("/api/poll/vote", json={"poll_id": poll["poll_id"], "selected_option": opt, "student_id": s["id"]}))
        _ok(c.post(f"/api/poll/{poll['poll_id']}/close"))

        # Lecture summaries (weeks 5 and 6) and homework reviews are added by pregen.py.

        forum_threads = []
        for author, title, content, replies in THREADS:
            post = _ok(c.post(f"/api/courses/{course_id}/posts",
                              json={"author_id": author, "title": title, "content": content}))
            for r_author, r_text in replies:
                _ok(c.post(f"/api/posts/{post['id']}/comments", json={"author_id": r_author, "content": r_text}))
            forum_threads.append(post["id"])

        for sid, text in SUGGESTIONS:
            name = next(s["name"] for s in STUDENTS if s["id"] == sid)
            _ok(c.post("/api/forum/posts", json={
                "session_id": session_id, "author_id": sid, "author_name": name, "author_role": "student",
                "post_type": "private_message", "content": text}))

        # Most of the class has already checked in by QR; the phone student checks in on camera.
        token = _ok(c.post("/api/attendance/checkin/trigger", json={
            "session_id": session_id, "lecturer_id": LECTURER["id"], "ttl_seconds": 3600}))["token"]
        for s in STUDENTS[1:18]:  # 17 + the phone student = the 18 in the class photo
            _ok(c.post("/api/attendance/checkin/submit", json={"token": token, "student_id": s["id"], "full_name": s["name"]}))

    seed = {
        "lecturer": {"id_number": lecturer["id_number"], "user_id": lecturer["user_id"],
                     "full_name": lecturer["full_name"], "role": "lecturer"},
        "phone_student": {"id_number": PHONE_STUDENT["id"], "user_id": PHONE_STUDENT["id"],
                          "full_name": PHONE_STUDENT["name"], "role": "student"},
        "course_id": course_id,
        "course_name": COURSE_NAME,
        "session_id": session_id,
        "thread_ids": forum_threads,
    }
    (WORK_DIR / "seed.json").write_text(json.dumps(seed, indent=2), encoding="utf-8")
    print(f"Seeded course {course_id[:8]} / session {session_id[:8]}")
    return seed


if __name__ == "__main__":
    main()
