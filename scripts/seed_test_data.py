"""Seed the isolated Loomed TEST environment with invented data (never the demo).

    python scripts/seed_test_data.py            # start the test env if needed, seed once (idempotent)
    python scripts/seed_test_data.py --reset    # wipe the test env (DB, uploads, reports, repos) and reseed
    python scripts/seed_test_data.py --remove   # stop the test container and delete ALL test data (.test-env/)

The test env is the `loomed-test` compose service (profile "test", port 8099, data in .test-env/).
Every write is refused unless /api/health reports "environment": "test", so this script cannot
touch the demo on port 8000. AI is mocked (canned fixtures) unless LOOMED_TEST_AI_MOCK=0.

Seeds: 1 course, 2 lecturers, 30 students (English and Hebrew names, two identical names, one
100-character name), 3 sessions, check-in attendance (present / late / absent), 2 polls, a 5-question
quiz with answers, forum threads with replies, private messages, and homework reviews ("grades")
of the 5 local test repos. All TEST DATA.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

REPO_DIR = Path(__file__).resolve().parents[1]
TEST_ENV = REPO_DIR / ".test-env"
FIXTURES = REPO_DIR / "tests" / "fixtures" / "dummy"
BASE_URL = os.environ.get("LOOMED_TEST_URL", "http://localhost:8099")
SEED_FILE = TEST_ENV / "seed.json"
COMPOSE = ["docker", "compose", "--profile", "test"]
MIRROR_OWNER = "test-data-org"

COURSE_NAME = "TEST DATA: Software Design 101"
LECTURERS = [
    {"id": "test-lecturer-alpha", "name": "Dr. Test Lecturer-Alpha (TEST DATA)"},  # the env's default lecturer
    {"id": "test-lecturer-beta", "name": "Dr. Test Lecturer-Beta (TEST DATA)"},
]
LECTURER_PASSWORD = "test-only-pass"
LONG_NAME = ("Maximiliana Alexandrina Konstantinopoulou-Vanderbilt-Ben-Shimon "
             "de la Cruz Abramovich-Itoh TEST DATA")  # exactly 100 characters (the API limit)
NAMES = [
    "Avery Test", "Noa Cohen", "נועה כהן", "Liam Okafor", "יונתן לוי", "Maya Patel", "Daniel Rosen",
    "שירה מזרחי", "Omar Haddad", "Tamar Friedman", "Ethan Brooks", "אורי בן דוד", "Lea Fontaine",
    "Yuki Tanaka", "מיכל אברהם", "Sofia Marino", "Ido Peretz", "רוני שפירא", "Grace Kim", "Amir Nasser",
    "Hila Katz", "Lucas Silva", "אלון גולן", "Zara Nwosu", "Itai Levi", "Priya Raman",
    "Itai Levi",  # two students with the same name, different IDs
    "דנה רוזנברג", "Felix Lindgren", LONG_NAME,
]
REPOS = ["good-pricing", "average-pricing", "average-pricing-copy", "no-readme-pricing", "broken-tests-pricing"]
SCENARIO_REPOS = ["scenario-503-once", "scenario-malformed-json", "scenario-quota"]


def students() -> list[dict]:
    assert len(NAMES) == 30 and len(LONG_NAME) == 100, (len(NAMES), len(LONG_NAME))
    return [{"id": f"test-stu-{i:02d}", "name": name} for i, name in enumerate(NAMES, start=1)]


def repo_url(name: str) -> str:
    return f"https://github.com/{MIRROR_OWNER}/{name}"


# ---------------------------------------------------------------- environment
def health(timeout: float = 3) -> dict | None:
    try:
        return httpx.get(f"{BASE_URL}/api/health", timeout=timeout).json()
    except Exception:
        return None


def require_test_env() -> dict:
    h = health()
    if not h or h.get("environment") != "test":
        raise SystemExit(f"Refusing to continue: {BASE_URL} is not the Loomed TEST environment ({h}).")
    return h


def build_repos() -> None:
    """Turn the fixture sources into bare git repos at .test-env/repos/test-data-org/<name>.git."""
    target_root = TEST_ENV / "repos" / MIRROR_OWNER
    shutil.rmtree(target_root, ignore_errors=True)
    target_root.mkdir(parents=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "TEST DATA", "GIT_AUTHOR_EMAIL": "test-data@example.invalid",
           "GIT_COMMITTER_NAME": "TEST DATA", "GIT_COMMITTER_EMAIL": "test-data@example.invalid",
           "GIT_AUTHOR_DATE": "2026-01-01T10:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T10:00:00Z"}
    for name in REPOS + SCENARIO_REPOS:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / name
            shutil.copytree(FIXTURES / "repos" / name, work)
            for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "TEST DATA submission"]):
                subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=work, env=env, check=True,
                               timeout=60, capture_output=True)
            subprocess.run(["git", "clone", "-q", "--bare", str(work), str(target_root / f"{name}.git")],
                           env=env, check=True, timeout=60, capture_output=True)
    print(f"built {len(REPOS) + len(SCENARIO_REPOS)} local test repos in {target_root}")


def start_env(ai_mock: bool = True) -> None:
    for sub in ("data", "uploads", "reports"):
        (TEST_ENV / sub).mkdir(parents=True, exist_ok=True)
    if not (TEST_ENV / "repos" / MIRROR_OWNER).exists():
        build_repos()
    env = {**os.environ, "LOOMED_TEST_AI_MOCK": "1" if ai_mock else "0"}
    subprocess.run([*COMPOSE, "up", "-d", "--force-recreate", "loomed-test"], cwd=REPO_DIR, env=env,
                   check=True, timeout=300, capture_output=True)
    deadline = time.time() + 120
    while time.time() < deadline:
        h = health()
        if h and h.get("environment") == "test":
            print(f"test env up at {BASE_URL} (AI {'mock' if h.get('ai_mock') else 'LIVE'})")
            return
        time.sleep(1)
    raise SystemExit("test env did not become healthy; see `docker logs loomed-test`")


def stop_env() -> None:
    subprocess.run([*COMPOSE, "rm", "-sf", "loomed-test"], cwd=REPO_DIR, check=False, timeout=120,
                   capture_output=True)


def remove_all() -> None:
    stop_env()
    shutil.rmtree(TEST_ENV, ignore_errors=True)
    print("removed the loomed-test container and all test data (.test-env/)")


def in_container(code: str) -> str:
    """Run Python inside the test container (only used for test-DB edits such as backdating)."""
    out = subprocess.run(["docker", "exec", "loomed-test", "python", "-c", code], check=True, timeout=120,
                         capture_output=True, text=True)
    return out.stdout.strip()


# ---------------------------------------------------------------- seeding
def _ok(res: httpx.Response) -> dict:
    if res.status_code >= 400:
        raise SystemExit(f"{res.request.method} {res.request.url} -> {res.status_code}: {res.text[:300]}")
    return res.json()


def seed() -> dict:
    require_test_env()
    c = httpx.Client(base_url=BASE_URL, timeout=120)
    roster = students()

    for lec in LECTURERS:
        _ok(c.post("/api/auth/login", json={"id_number": lec["id"], "full_name": lec["name"],
                                             "password": LECTURER_PASSWORD, "role": "lecturer"}))
    course = _ok(c.post("/api/courses", json={"name": COURSE_NAME, "lecturer_id": LECTURERS[0]["id"]}))
    course_id = course["id"]
    for s in roster:
        _ok(c.post("/api/auth/login", json={"id_number": s["id"], "full_name": s["name"], "role": "student"}))
        _ok(c.post("/api/enroll", json={"student_id": s["id"], "course_id": course_id}))
        _ok(c.post("/api/enroll/approve", json={"student_id": s["id"], "course_id": course_id}))

    sessions = []
    for n in (1, 2, 3):
        sess = _ok(c.post("/api/session/start", json={"course_name": COURSE_NAME, "course_id": course_id,
                                                       "lecturer_id": LECTURERS[0]["id"]}))
        sessions.append(sess["session_id"] if "session_id" in sess else sess["id"])

    # Attendance by self check-in: sessions 1 and 2 (present / late / absent); session 3 stays empty.
    attendance = {}
    for sid, (present, late) in zip(sessions[:2], [(range(0, 22), range(22, 26)), (range(0, 25), range(25, 27))]):
        token = _ok(c.post("/api/attendance/checkin/trigger",
                           json={"session_id": sid, "lecturer_id": LECTURERS[0]["id"], "ttl_seconds": 3600}))["token"]
        for i in list(present) + list(late):
            s = roster[i]
            _ok(c.post("/api/attendance/checkin/submit", json={"token": token, "student_id": s["id"], "full_name": s["name"]}))
        late_ids = [roster[i]["id"] for i in late]
        attendance[sid] = {"present": [roster[i]["id"] for i in present], "late": late_ids,
                           "absent": [s["id"] for s in roster if s["id"] not in {roster[i]["id"] for i in list(present) + list(late)}]}
        # The app has no "late" status: model lateness as a check-in 20 minutes after the start (test DB only).
        in_container(
            "from datetime import timedelta\n"
            "from app.database import SessionLocal\nfrom app.models import AttendanceCheckIn, LectureSession\n"
            f"db = SessionLocal(); sess = db.get(LectureSession, {sid!r}); late = set({late_ids!r})\n"
            "start = sess.start_time\n"
            f"for row in db.query(AttendanceCheckIn).filter(AttendanceCheckIn.session_id == {sid!r}):\n"
            "    row.checked_in_at = start + timedelta(minutes=20 if row.student_id in late else 2)\n"
            "db.commit()\n"
        )

    # Polls: one closed (session 1), one still open (session 2).
    poll_1 = _ok(c.post("/api/poll/create", json={"session_id": sessions[0], "prompt": "[TEST] Was the SOLID recap clear?",
                                                   "option_1": "Yes", "option_2": "Partly", "option_3": "No"}))
    for i, s in enumerate(roster[:20]):
        _ok(c.post("/api/poll/vote", json={"poll_id": poll_1["poll_id"], "selected_option": ["Yes", "Partly", "No"][i % 3 if i % 4 else 0],
                                            "student_id": s["id"]}))
    _ok(c.post(f"/api/poll/{poll_1['poll_id']}/close"))
    poll_2 = _ok(c.post("/api/poll/create", json={"session_id": sessions[1], "prompt": "[TEST] Ready for Homework 1?",
                                                   "option_1": "Ready", "option_2": "Need a recap"}))
    for i, s in enumerate(roster[:10]):
        _ok(c.post("/api/poll/vote", json={"poll_id": poll_2["poll_id"], "selected_option": "Ready" if i < 7 else "Need a recap",
                                            "student_id": s["id"]}))

    # Quiz: 5 questions; 15 students answer question 1 (their "grades": correct or not).
    with (FIXTURES / "quiz" / "quiz-5-questions.xlsx").open("rb") as fh:
        _ok(c.post("/api/quiz/upload-excel", data={"session_id": sessions[1]},
                   files={"file": ("quiz-5-questions.xlsx", fh, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}))
    quiz_token = _ok(c.post("/api/quiz/trigger", json={"session_id": sessions[1], "lecturer_id": LECTURERS[0]["id"]}))["token"]
    for i, s in enumerate(roster[:15]):
        _ok(c.post("/api/quiz/submit", json={"token": quiz_token, "student_id": s["id"], "full_name": s["name"],
                                              "selected_option": "A" if i % 5 else "B"}))

    # Forum threads with replies, and private messages to the lecturer.
    threads = [
        (roster[1], "[TEST] Strategy vs State?", "TEST DATA question: when do I pick State over Strategy?",
         [(LECTURERS[0]["id"], "TEST DATA answer: State changes itself; Strategy is chosen by the client."),
          (roster[3]["id"], "TEST DATA: thanks, that helps!")]),
        (roster[2], "[TEST] שאלה על שיעורי הבית", "TEST DATA: האם צריך בדיקות גבולות לכל אסטרטגיה?",
         # (A course has one lecturer; Lecturer-Beta does not teach it, so the forum rightly refuses them: 403.)
         [(roster[5]["id"], "TEST DATA: כן, לכל מחלקה.")]),
        (roster[29], "[TEST] Long name check", "TEST DATA post from the student with the 100-character name.", []),
    ]
    thread_ids = []
    for author, title, content, replies in threads:
        post = _ok(c.post(f"/api/courses/{course_id}/posts", json={"author_id": author["id"], "title": title, "content": content}))
        thread_ids.append(post["id"])
        for reply_author, text in replies:
            _ok(c.post(f"/api/posts/{post['id']}/comments", json={"author_id": reply_author, "content": text}))
    for s, text in [(roster[4], "TEST DATA: could you post the slides?"), (roster[6], "TEST DATA: the QR was hard to read.")]:
        _ok(c.post("/api/forum/posts", json={"session_id": sessions[0], "course_name": COURSE_NAME, "author_id": s["id"],
                                              "author_name": s["name"], "author_role": "student",
                                              "post_type": "private_message", "content": text}))

    # Homework "grades": one cohort review of the 5 local repos (mocked AI unless LOOMED_TEST_AI_MOCK=0).
    reviews = _ok(c.post("/api/ai/review-homework", json={"session_id": sessions[1], "repo_urls": [repo_url(r) for r in REPOS]}))

    data = {"TEST_DATA": True, "base_url": BASE_URL, "course_id": course_id, "course_name": COURSE_NAME,
            "lecturers": LECTURERS, "lecturer_password": LECTURER_PASSWORD, "students": roster,
            "sessions": sessions, "attendance": attendance, "polls": [poll_1["poll_id"], poll_2["poll_id"]],
            "quiz_token": quiz_token, "thread_ids": thread_ids,
            "reviews": [{"label": r["submission_label"], "score": r["score"], "mode": r["analysis_mode"]} for r in reviews["reviews"]]}
    SEED_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"seeded course {course_id[:8]}: 2 lecturers, {len(roster)} students, 3 sessions, 2 polls, 5 quiz questions, "
          f"{len(threads)} threads, {len(reviews['reviews'])} reviews")
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true", help="wipe the test env and reseed")
    ap.add_argument("--remove", action="store_true", help="stop the test env and delete all test data")
    args = ap.parse_args()
    if args.remove:
        remove_all()
        return
    if args.reset:
        stop_env()
        for sub in ("data", "uploads", "reports", "repos"):
            shutil.rmtree(TEST_ENV / sub, ignore_errors=True)
        SEED_FILE.unlink(missing_ok=True)
    if not (health() or {}).get("environment") == "test":
        start_env(ai_mock=True)
    if SEED_FILE.exists():
        existing = json.loads(SEED_FILE.read_text(encoding="utf-8"))
        courses = httpx.get(f"{BASE_URL}/api/courses", timeout=30).json()
        if any(co["id"] == existing["course_id"] for co in courses):
            print(f"already seeded (course {existing['course_id'][:8]}); use --reset to reseed")
            return
    seed()


if __name__ == "__main__":
    sys.exit(main())
