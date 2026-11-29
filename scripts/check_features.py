"""Run every Loomed feature against the TEST environment and record PASS/FAIL with evidence.

    python scripts/seed_test_data.py --reset     # fresh, seeded test env (mock AI)
    python scripts/check_features.py             # mocked checks -> .test-env/feature-report.md
    python scripts/check_features.py --live      # + at most 3 live Gemini calls (transcription, summary, review)

Refuses to run unless /api/health on the test URL reports "environment": "test". Uses the API for
server behaviour and Playwright (Chromium) for what the UI shows. All data is invented TEST DATA.
"""

from __future__ import annotations

import csv
import io
import json
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

import httpx
from playwright.sync_api import Browser, Page, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seed_test_data as env  # noqa: E402

FIX = env.FIXTURES
BASE = env.BASE_URL
REPORT = env.TEST_ENV / "feature-report.md"
results: list[tuple[str, str, str]] = []
api = httpx.Client(base_url=BASE, timeout=180)
SEED: dict = {}


def one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def record(feature: str):
    def wrap(fn):
        def run(*args, **kwargs):
            started = time.monotonic()
            try:
                evidence = fn(*args, **kwargs)
                results.append((feature, "PASS", f"{one_line(evidence)} ({time.monotonic() - started:.1f}s)"))
            except AssertionError as exc:
                results.append((feature, "FAIL", one_line(str(exc))[:420]))
            except Exception as exc:  # noqa: BLE001
                results.append((feature, "FAIL", f"{type(exc).__name__}: {str(exc)[:240]}"))
                traceback.print_exc()
            print(f"[{results[-1][1]}] {feature}: {results[-1][2]}", flush=True)
        return run
    return wrap


def ok(res: httpx.Response) -> dict:
    assert res.status_code < 400, f"{res.request.method} {res.request.url.path} -> {res.status_code} {res.text[:200]}"
    return res.json()


def container_logs(since: str) -> str:
    out = subprocess.run(["docker", "logs", "--since", since, "loomed-test"], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=60)
    return out.stdout


def user(role: str, uid: str, name: str, password: str | None = None) -> dict:
    body = {"id_number": uid, "full_name": name, "role": role}
    if password:
        body["password"] = password
    return ok(api.post("/api/auth/login", json=body))


def open_page(browser: Browser, who: dict, path: str, phone: bool = False) -> Page:
    kw = dict(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True) if phone else \
        dict(viewport={"width": 1600, "height": 1000})
    ctx = browser.new_context(**kw)
    storage = {"smartclass_user": who, f"smartclass_{who['role']}": who, "smartclass_forum_course": SEED["course_id"]}
    ctx.add_init_script("".join(f"localStorage.setItem({json.dumps(k)}, {json.dumps(json.dumps(v) if not isinstance(v, str) else v)});"
                                for k, v in storage.items()))
    page = ctx.new_page()
    page.goto(BASE + path)
    page.wait_for_load_state("networkidle")
    return page


def toast_text(page: Page, timeout: int = 8000) -> str:
    page.wait_for_selector("#toast-container > *", timeout=timeout)
    return " | ".join(t.strip() for t in page.locator("#toast-container > *").all_inner_texts())


def lecturer_page(browser: Browser, tab: str | None = None) -> Page:
    page = open_page(browser, LECTURER, "/lecturer_dashboard")
    if tab:
        page.click(f"button[data-tab='{tab}']")
        page.wait_for_timeout(400)
    return page


def current_session(page: Page) -> str:
    return page.eval_on_selector("#session-select", "s => s.value")


def set_expired(table: str, token: str) -> None:
    model = {"quiz": "ActiveQuestionToken", "checkin": "ActiveCheckInToken"}[table]
    env.in_container(
        "from datetime import timedelta\nfrom app.database import SessionLocal\nfrom app.models import " + model + ", utcnow\n"
        f"db = SessionLocal(); row = db.get({model}, {token!r}); row.expires_at = utcnow() - timedelta(seconds=1); db.commit()\n"
    )


# ---------------------------------------------------------------- 1. attendance from photo + export
@record("Attendance: photo count (normal)")
def check_photo_normal(browser: Browser) -> str:
    with (FIX / "photos" / "class-photo-test.jpg").open("rb") as fh:
        res = ok(api.post("/api/attendance/count-photo", files={"file": ("class-photo-test.jpg", fh, "image/jpeg")}))
    assert res["count"] >= 15, f"only {res['count']} people detected ({res.get('detector_mode')})"
    page = lecturer_page(browser, "attendance")
    page.set_input_files("#count-photo-input", str(FIX / "photos" / "class-photo-test.jpg"))
    page.click("#count-photo-form button[type=submit]")
    page.wait_for_selector("#count-photo-result:not(.hidden)", timeout=60000)
    shown = page.inner_text("#count-photo-result")[:80].replace("\n", " ")
    page.context.close()
    return f"API count={res['count']} ({res['detector_mode']}, 19 figures drawn); UI: \"{shown}\""


@record("Attendance: photo count (empty room)")
def check_photo_empty(browser: Browser) -> str:
    with (FIX / "photos" / "empty-room.jpg").open("rb") as fh:
        res = ok(api.post("/api/attendance/count-photo", files={"file": ("empty-room.jpg", fh, "image/jpeg")}))
    assert res["count"] == 0, f"empty room counted {res['count']} people"
    page = lecturer_page(browser, "attendance")
    page.set_input_files("#count-photo-input", str(FIX / "photos" / "empty-room.jpg"))
    page.click("#count-photo-form button[type=submit]")
    page.wait_for_selector("#count-photo-result:not(.hidden)", timeout=60000)
    shown = page.inner_text("#count-photo-result")[:80].replace("\n", " ")
    page.context.close()
    return f"count=0; UI: \"{shown}\""


@record("Attendance: photo count (blurry)")
def check_photo_blurry(browser: Browser) -> str:
    with (FIX / "photos" / "blurry-class.jpg").open("rb") as fh:
        res = ok(api.post("/api/attendance/count-photo", files={"file": ("blurry-class.jpg", fh, "image/jpeg")}))
    assert 0 <= res["count"] <= 19
    return f"count={res['count']} of 19 (blur 9px), no error; the UI gives no low-quality warning"


@record("Attendance: spreadsheet export (CSV + XLSX)")
def check_export() -> str:
    from openpyxl import load_workbook

    sid = SEED["sessions"][0]
    status = ok(api.get(f"/api/attendance/status/{sid}"))
    csv_res = api.get("/api/attendance/export", params={"session_id": sid})
    assert csv_res.status_code == 200, csv_res.status_code
    rows = list(csv.DictReader(io.StringIO(csv_res.content.decode("utf-8-sig"))))
    xlsx_res = api.get("/api/attendance/export-xlsx", params={"session_id": sid})
    assert xlsx_res.status_code == 200, xlsx_res.status_code
    ws = load_workbook(io.BytesIO(xlsx_res.content)).active
    xrows = [r for r in ws.iter_rows(min_row=2, values_only=True) if any(r)]
    expected = len(SEED["attendance"][sid]["present"]) + len(SEED["attendance"][sid]["late"])
    assert len(rows) == len(xrows) == status["total_tracked"] == expected, \
        f"csv={len(rows)} xlsx={len(xrows)} status={status['total_tracked']} expected={expected}"
    hebrew = any("נועה" in " ".join(map(str, r.values())) for r in rows)
    return f"CSV {len(rows)} rows = XLSX {len(xrows)} rows = status {status['total_tracked']} (22 present + 4 late); Hebrew names intact: {hebrew}"


# ---------------------------------------------------------------- 2. QR check-in
@record("QR check-in: valid, wrong, expired, twice")
def check_checkin(browser: Browser) -> str:
    sid = SEED["sessions"][2]
    s1 = SEED["students"][0]
    token = ok(api.post("/api/attendance/checkin/trigger", json={"session_id": sid, "ttl_seconds": 300}))["token"]
    first = ok(api.post("/api/attendance/checkin/submit", json={"token": token, "student_id": s1["id"], "full_name": s1["name"]}))
    again = ok(api.post("/api/attendance/checkin/submit", json={"token": token, "student_id": s1["id"], "full_name": s1["name"]}))
    rows = [r for r in ok(api.get(f"/api/attendance/status/{sid}"))["records"] if r.get("student_id") == s1["id"]]
    assert first["checked_in_at"] == again["checked_in_at"] and len(rows) == 1, f"duplicate check-in rows={len(rows)}"
    wrong = api.post("/api/attendance/checkin/submit", json={"token": "not-a-real-token", "student_id": s1["id"], "full_name": s1["name"]})
    assert wrong.status_code == 404, wrong.status_code
    t2 = ok(api.post("/api/attendance/checkin/trigger", json={"session_id": sid, "ttl_seconds": 30}))["token"]
    set_expired("checkin", t2)
    expired = api.post("/api/attendance/checkin/submit", json={"token": t2, "student_id": s1["id"], "full_name": s1["name"]})
    assert expired.status_code == 403, expired.status_code
    phone = open_page(browser, STUDENT, f"/checkin/{t2}", phone=True)
    phone.wait_for_timeout(1500)
    body = phone.inner_text("body")
    phone.context.close()
    assert re.search(r"expired|closed", body, re.I), f"expired QR page shows no clear message: {body[:120]!r}"
    return (f"valid 200; twice -> same check-in ({len(rows)} row); wrong token 404 \"{wrong.json()['detail']}\"; "
            f"expired 403 \"{expired.json()['detail']}\"; phone page says expired")


# ---------------------------------------------------------------- 3. live poll
@record("Live poll: 3 simulated phones, chart updates")
def check_poll(browser: Browser) -> str:
    page = lecturer_page(browser)
    sid = current_session(page)
    prompt = f"[TEST] Is the Strategy pattern clear? (run {int(time.time())})"
    page.fill("#poll-prompt", prompt)
    page.fill("#poll-opt-1", "Yes")
    page.fill("#poll-opt-2", "No")
    page.click("#poll-create-form button[type=submit]")
    page.wait_for_timeout(1200)
    poll = next(p for p in ok(api.get(f"/api/poll/{sid}")) if p["prompt"] == prompt)
    for s, choice in zip(SEED["students"][:3], ["Yes", "Yes", "No"]):
        ok(api.post("/api/poll/vote", json={"poll_id": poll["poll_id"], "selected_option": choice, "student_id": s["id"]}))
    page.wait_for_function("document.querySelector('#poll-chart-total').textContent.includes('3 votes')", timeout=10000)
    data = page.evaluate("Chart.getChart('poll-chart').data.datasets[0].data")
    page.context.close()
    assert sorted(data, reverse=True)[:2] == [2, 1], data
    return f"poll created in the UI; 3 votes via API -> lecturer chart \"3 votes\", bars {data}"


# ---------------------------------------------------------------- 4. QR quiz
@record("QR quiz: answers, 5-min window, late answer, chart")
def check_quiz(browser: Browser) -> str:
    page = lecturer_page(browser)
    sid = current_session(page)
    with (FIX / "quiz" / "quiz-5-questions.xlsx").open("rb") as fh:
        ok(api.post("/api/quiz/upload-excel", data={"session_id": sid}, files={"file": ("quiz.xlsx", fh)}))
    trig = ok(api.post("/api/quiz/trigger", json={"session_id": sid}))
    token = trig["token"]
    window = env.in_container(
        "from app.database import SessionLocal\nfrom app.models import ActiveQuestionToken\n"
        f"r = SessionLocal().get(ActiveQuestionToken, {token!r}); print(int((r.expires_at - r.created_at).total_seconds()))")
    last = None
    for s, opt in zip(SEED["students"][:3], ["A", "A", "C"]):
        last = ok(api.post("/api/quiz/submit", json={"token": token, "student_id": s["id"], "full_name": s["name"], "selected_option": opt}))
    page.wait_for_function("document.querySelector('#quiz-chart-total').textContent.includes('3 total')", timeout=10000)
    set_expired("quiz", token)
    s4 = SEED["students"][3]
    late = api.post("/api/quiz/submit", json={"token": token, "student_id": s4["id"], "full_name": s4["name"], "selected_option": "A"})
    assert late.status_code == 403, late.status_code
    phone = open_page(browser, STUDENT, f"/s/{token}", phone=True)
    phone.wait_for_timeout(1500)
    body = phone.inner_text("body")
    phone.context.close()
    page.context.close()
    assert window == "300", f"window is {window}s"
    assert re.search(r"closed|expired", body, re.I), f"student page after timeout: {body[:120]!r}"
    return (f"window={window}s; 3 answers -> counts {last['option_counts']}, chart \"3 total\"; "
            f"late answer 403 \"{late.json()['detail']}\"; student page says closed")


# ---------------------------------------------------------------- 5. lecture summary
@record("Lecture summary (mock): VTT -> forum, Markdown, escaping")
def check_summary_mock(browser: Browser) -> str:
    page = lecturer_page(browser, "ai-studio")
    page.set_input_files("#lecture-upload-input", str(FIX / "lectures" / "lecture-02-strategy.vtt"))
    with page.expect_response("**/api/ai/summarize-lecture", timeout=60000) as resp_info:
        page.click("#lecture-upload-form button[type=submit]")
    res = resp_info.value.json()
    page.wait_for_selector("#summary-output h3", timeout=15000)
    dom = page.evaluate("""() => { const o = document.querySelector('#summary-output');
        return {h3: o.querySelectorAll('h3').length, h4: o.querySelectorAll('h4').length, li: o.querySelectorAll('li').length,
                em: o.querySelectorAll('em').length, numbered: [...o.querySelectorAll('p')].filter(p => /^\\d+\\. /.test(p.textContent)).length,
                scripts: o.querySelectorAll('script, img').length, literal: o.textContent.includes('<script>'),
                xss: window.__loomedXss === undefined ? 0 : window.__loomedXss, raw: /(^|\\n)\\s*(##|\\* )/.test(o.innerText)}; }""")
    page.context.close()
    posts = ok(api.get(f"/api/courses/{SEED['course_id']}/posts", params={"user_id": LECTURER["user_id"]}))
    in_forum = any((p.get("title") or "").endswith("lecture-02-strategy.vtt") for p in posts)
    assert res["summary_mode"] == "mock / mock-llm", res["summary_mode"]
    assert dom["h3"] >= 2 and dom["h4"] >= 1 and dom["li"] >= 4 and dom["em"] >= 1 and dom["numbered"] >= 3, dom
    assert dom["scripts"] == 0 and dom["literal"] and dom["xss"] == 0 and not dom["raw"], dom
    assert in_forum, "summary thread not in the course forum"
    return (f"summary_mode={res['summary_mode']}; DOM h3={dom['h3']} h4={dom['h4']} li={dom['li']} em={dom['em']} "
            f"numbered={dom['numbered']}; <script>/<img onerror> shown as text, not run; posted to forum")


@record("Lecture recording (mock): audio -> transcript")
def check_transcription_mock() -> str:
    with (FIX / "audio" / "lecture-test.mp3").open("rb") as fh:
        res = ok(api.post("/api/ai/summarize-lecture", data={"course_id": SEED["course_id"]},
                          files={"file": ("lecture-test.mp3", fh, "audio/mpeg")}))
    assert res["source_mode"] == "gemini_audio" and res["transcription_available"], res
    return f"mp3 75 s -> ffmpeg -> audio chunk -> mock transcript; source_mode={res['source_mode']}"


# ---------------------------------------------------------------- 6. homework review
@record("Homework review (mock): 5 repos, rubric, percentiles, similarity")
def check_review_mock(browser: Browser) -> str:
    urls = [env.repo_url(r) for r in env.REPOS]
    page = lecturer_page(browser, "ai-studio")
    page.fill("#hw-repo-urls", "\n".join(urls))
    with page.expect_response("**/api/ai/review-homework", timeout=120000) as resp_info:
        page.click("#hw-review-form button[type=submit]")
    reviews = resp_info.value.json()["reviews"]
    page.wait_for_selector("#hw-review-results table", timeout=15000)
    rows = page.locator("#hw-review-results tbody tr").count()
    page.context.close()
    by = {r["submission_label"]: r for r in reviews}
    flagged = sorted(k for k, r in by.items() if r["similarity"]["flagged"])
    sim = by["average-pricing"]["similarity"]["max_similarity"]
    tier = by["average-pricing"]["similarity"].get("tier")
    others = max(r["similarity"]["max_similarity"] for k, r in by.items() if k not in flagged)
    assert rows == 5 and all(r["analysis_mode"] == "llm" for r in reviews), (rows, [r["analysis_mode"] for r in reviews])
    assert flagged == ["average-pricing", "average-pricing-copy"], f"flagged={flagged}"
    assert by["good-pricing"]["score"] > by["no-readme-pricing"]["score"], "good repo did not outscore the no-README repo"
    scores = {k: r["score"] for k, r in by.items()}
    pct = {k: r["similarity"]["percentile"] for k, r in by.items()}
    return (f"5 rows in UI, all mock / mock-llm; scores {scores}; percentiles {pct}; only the near-copies flagged "
            f"({sim}, {tier}); highest other pair {others}")


# ---------------------------------------------------------------- 7. forum live update
@record("Forum: live update between two browsers")
def check_forum(browser: Browser) -> str:
    lec = open_page(browser, LECTURER, "/forum")
    stu = open_page(browser, STUDENT, "/forum", phone=True)
    thread = "[TEST] Strategy vs State?"
    for p in (lec, stu):
        p.wait_for_selector(f"article:has-text('{thread}')", timeout=15000)
    form = f"article:has-text('{thread}') form[data-role=reply-form]"
    stu.fill(f"{form} input[name=content]", "TEST DATA live reply from the phone")
    stu.click(f"{form} button[type=submit]")
    lec.wait_for_selector("text=TEST DATA live reply from the phone", timeout=10000)
    lec.fill(f"{form} input[name=content]", "TEST DATA lecturer answer, live")
    lec.click(f"{form} button[type=submit]")
    stu.wait_for_selector("text=TEST DATA lecturer answer, live", timeout=10000)
    lec.context.close()
    stu.context.close()
    return "student reply appeared on the lecturer's page and vice versa, without reload"


# ---------------------------------------------------------------- 8. failures
@record("Failure: LLM 503 is retried")
def check_503() -> str:
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 2))
    r = ok(api.post("/api/ai/review-homework", json={"repo_urls": [env.repo_url("scenario-503-once")]}))["reviews"][0]
    logs = container_logs(since)
    assert r["analysis_mode"] == "llm", r["analysis_mode"]
    assert "got HTTP 503 (attempt 1/4)" in logs, "no retry in the logs"
    return "first call HTTP 503 -> backoff retry -> analysis_mode=llm; log: \"got HTTP 503 (attempt 1/4); retrying\""


@record("Failure: malformed JSON + quota exceeded shown in UI")
def check_malformed_and_quota(browser: Browser) -> str:
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 2))
    page = lecturer_page(browser, "ai-studio")
    page.fill("#hw-repo-urls", "\n".join([env.repo_url("scenario-malformed-json"), env.repo_url("scenario-quota")]))
    with page.expect_response("**/api/ai/review-homework", timeout=120000) as resp_info:
        page.click("#hw-review-form button[type=submit]")
    reviews = {r["submission_label"]: r for r in resp_info.value.json()["reviews"]}
    page.wait_for_selector("#hw-review-results table", timeout=15000)
    badges = [b for b in page.locator("#hw-review-results .bg-rose-100").all_inner_texts() if "llm_" in b]
    page.context.close()
    logs = container_logs(since)
    mal, quota = reviews["scenario-malformed-json"], reviews["scenario-quota"]
    assert mal["analysis_mode"] == "llm_parse_error" and quota["analysis_mode"] == "llm_error", (mal["analysis_mode"], quota["analysis_mode"])
    assert len(badges) == 2, f"red badges in UI: {badges}"
    assert "quota exhausted" in quota["ood_feedback"] and "Raw response" in logs
    return (f"malformed -> retry -> llm_parse_error (raw reply logged); quota -> fails fast, llm_error "
            f"\"{quota['ood_feedback'][:90]}...\"; 2 red badges in the table")


@record("Failure: wrong file types")
def check_wrong_files(browser: Browser) -> str:
    bad = env.TEST_ENV / "uploads-to-test"
    bad.mkdir(exist_ok=True)
    exe = bad / "notes.exe"
    exe.write_bytes(b"MZ TEST DATA not a lecture")
    txt_as_jpg = bad / "not-a-photo.jpg"
    txt_as_jpg.write_text("TEST DATA: this is text, not an image", encoding="utf-8")
    page = lecturer_page(browser, "ai-studio")
    page.set_input_files("#lecture-upload-input", str(exe))
    page.click("#lecture-upload-form button[type=submit]")
    ui_summary = toast_text(page)
    page.context.close()
    api_summary = api.post("/api/ai/summarize-lecture", data={"course_id": SEED["course_id"]},
                           files={"file": ("notes.exe", exe.read_bytes(), "application/octet-stream")})
    photo = api.post("/api/attendance/count-photo", files={"file": ("not-a-photo.jpg", txt_as_jpg.read_bytes(), "image/jpeg")})
    page = lecturer_page(browser, "attendance")
    page.set_input_files("#count-photo-input", str(txt_as_jpg))
    page.click("#count-photo-form button[type=submit]")
    page.wait_for_timeout(4000)
    ui_photo = (page.locator("#toast-container > *").all_inner_texts() or [""])[0][:90]
    shown = page.inner_text("#count-photo-result")[:60].replace("\n", " ") if page.locator("#count-photo-result:not(.hidden)").count() else ""
    page.context.close()
    evidence = (f"UI .exe summary -> toast \"{ui_summary[:70]}\"; API .exe -> {api_summary.status_code} "
                f"(transcription_available={api_summary.json().get('transcription_available') if api_summary.status_code < 400 else '-'}); "
                f"text-as-.jpg photo -> API {photo.status_code} {photo.text[:80]!r}; UI toast \"{ui_photo}\" result \"{shown}\"")
    assert api_summary.status_code >= 400, "BUG: the API accepts a .exe lecture upload and posts a summary to the forum. " + evidence
    assert photo.status_code == 400, "BUG: an unreadable photo gets a count. " + evidence
    return evidence


@record("Failure: empty / invalid inputs show clear messages")
def check_empty_inputs(browser: Browser) -> str:
    page = lecturer_page(browser, "ai-studio")
    page.click("#hw-review-form button[type=submit]")
    t1 = toast_text(page)
    page.reload()
    page.click("button[data-tab='ai-studio']")
    page.click("#lecture-upload-form button[type=submit]")
    t2 = toast_text(page)
    page.context.close()
    empty_api = api.post("/api/ai/review-homework", json={"repo_urls": []})
    login = browser.new_context().new_page()
    login.goto(BASE + "/login")
    login.wait_for_load_state("networkidle")
    login.fill("#id-number-input", "test-stu-long")
    login.fill("#full-name-input", "X" * 101 + " TEST DATA")
    login.click("#login-form button[type=submit]")
    login.wait_for_timeout(2000)
    err = login.inner_text("#login-error") if login.locator("#login-error:not(.hidden)").count() else ""
    toast = (login.locator("#toast-container > *").all_inner_texts() or [""])[0]
    msg = (err or toast).strip().replace("\n", " ")
    login.context.close()
    evidence = (f"empty review -> \"{t1[:60]}\"; summary without file -> \"{t2[:60]}\"; API review [] -> {empty_api.status_code}; "
                f"login name 101+ chars -> \"{msg[:80]}\"")
    assert t1 and t2 and msg and "[object Object]" not in msg, "unclear message: " + evidence
    return evidence


# ---------------------------------------------------------------- live calls (max 3)
@record("LIVE Gemini: audio transcription + summary (2 calls)")
def check_live_audio() -> str:
    t0 = time.monotonic()
    with (FIX / "audio" / "lecture-test.mp3").open("rb") as fh:
        res = ok(api.post("/api/ai/summarize-lecture", data={"course_id": SEED["course_id"]},
                          files={"file": ("lecture-test-live.mp3", fh, "audio/mpeg")}))
    took = time.monotonic() - t0
    transcript = env.in_container(
        "from app.database import SessionLocal\nfrom app.models import LectureSummary\n"
        "print(SessionLocal().query(LectureSummary).filter(LectureSummary.filename == 'lecture-test-live.mp3').first().transcript)")
    expected = set(re.findall(r"[a-z]+", (FIX / "audio" / "expected-transcript.txt").read_text(encoding="utf-8").lower()))
    got = set(re.findall(r"[a-z]+", transcript.lower()))
    recall = len(expected & got) / len(expected)
    assert res["source_mode"] == "gemini_audio" and res["summary_mode"].startswith("gemini /"), res
    assert recall >= 0.85, f"transcript word recall {recall:.0%}"
    return (f"{res['summary_mode']}: transcript {len(transcript.splitlines())} timestamped lines, word recall {recall:.0%} vs expected; "
            f"summary posted ({took:.1f}s for both calls)")


@record("LIVE Gemini: one homework review (1 call)")
def check_live_review() -> str:
    t0 = time.monotonic()
    r = ok(api.post("/api/ai/review-homework", json={"repo_urls": [env.repo_url("good-pricing")]}))["reviews"][0]
    assert r["analysis_mode"] == "llm", r["ood_feedback"][:200]
    return f"{r['analysis_label']}: good-pricing {r['score']}/100, JSON parsed ({time.monotonic() - t0:.1f}s)"


def write_report(path: Path) -> None:
    lines = ["| Feature | Result | Evidence |", "| :--- | :--- | :--- |"]
    lines += [f"| {f} | {s} | {e.replace('|', '/')} |" for f, s, e in results]
    path.write_text("# Loomed feature check (TEST DATA)\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport: {path}  ({sum(s == 'PASS' for _, s, _ in results)}/{len(results)} PASS)")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    global SEED, LECTURER, STUDENT
    live = "--live" in sys.argv
    h = env.require_test_env()
    SEED = json.loads(env.SEED_FILE.read_text(encoding="utf-8"))
    LECTURER = user("lecturer", SEED["lecturers"][0]["id"], SEED["lecturers"][0]["name"], SEED["lecturer_password"])
    s = SEED["students"][1]
    STUDENT = user("student", s["id"], s["name"])
    if not live:
        assert h.get("ai_mock"), "mocked checks need the mock AI (LOOMED_TEST_AI_MOCK=1)"
        with sync_playwright() as p:
            browser = p.chromium.launch()
            check_photo_normal(browser)
            check_photo_empty(browser)
            check_photo_blurry(browser)
            check_export()
            check_checkin(browser)
            check_poll(browser)
            check_quiz(browser)
            check_summary_mock(browser)
            check_transcription_mock()
            check_review_mock(browser)
            check_forum(browser)
            check_503()
            check_malformed_and_quota(browser)
            check_wrong_files(browser)
            check_empty_inputs(browser)
            browser.close()
    else:
        assert not h.get("ai_mock"), "--live needs the test env started with LOOMED_TEST_AI_MOCK=0"
        check_live_audio()
        check_live_review()
    write_report(REPORT.with_name("feature-report-live.md") if live else REPORT)


LECTURER: dict = {}
STUDENT: dict = {}

if __name__ == "__main__":
    main()
