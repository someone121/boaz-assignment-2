"""Record short clips of the real running Loomed app with Playwright.

Each scene drives the actual UI (desktop lecturer at 1920x1080, phone student at 390x844)
while background threads call the public API as other students (votes, answers).
Every scene logs timestamps (`marks`) so edit.py can trim clips precisely.

    python promo/scripts/record.py                # all scenes
    python promo/scripts/record.py poll quiz      # only some scenes
"""

from __future__ import annotations

import json
import random
import sys
import threading
import time
from pathlib import Path

import httpx
from playwright.sync_api import BrowserContext, Page, sync_playwright

from common import ASSETS_DIR, BASE_URL, CLIPS_DIR, HOMEWORK_REPOS, PHONE_STUDENT, STUDENTS, WORK_DIR

DESKTOP = {"width": 1920, "height": 1080}
PHONE = {"width": 390, "height": 844}
PHONE_VIDEO = {"width": 390, "height": 844}  # Playwright records at CSS-pixel size

# A visible cursor (desktop) and tap ripples (phone): headless video shows neither by default.
POINTER_JS = r"""
(() => {
  const isTouch = %(touch)s;
  const css = `
    #__promo_cursor{position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;
      transition:transform 40ms linear;will-change:transform}
    .__promo_ripple{position:fixed;z-index:2147483646;pointer-events:none;border-radius:9999px;
      width:46px;height:46px;margin:-23px 0 0 -23px;background:rgba(192,133,82,.35);
      border:2px solid rgba(140,90,60,.75);animation:__promo_r .55s ease-out forwards}
    @keyframes __promo_r{from{transform:scale(.3);opacity:1}to{transform:scale(1.5);opacity:0}}
    html{scroll-behavior:smooth}`;
  const ripple = (x, y) => {
    const r = document.createElement('div'); r.className = '__promo_ripple';
    r.style.left = x + 'px'; r.style.top = y + 'px';
    document.body.appendChild(r); setTimeout(() => r.remove(), 600);
  };
  const boot = () => {
    const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    if (isTouch) {
      document.addEventListener('touchstart', e => { const t = e.touches[0]; ripple(t.clientX, t.clientY); }, true);
      return;
    }
    const c = document.createElement('div'); c.id = '__promo_cursor';
    c.innerHTML = '<svg width="30" height="30" viewBox="0 0 30 30"><path d="M5 3 L5 24 L10.5 18.6 L14.4 27 L18.2 25.3 L14.4 17.2 L22 17.2 Z" fill="#4b2e2b" stroke="#fff8f0" stroke-width="1.8" stroke-linejoin="round"/></svg>';
    document.body.appendChild(c);
    const place = (x, y) => { c.style.transform = `translate(${x - 5}px, ${y - 3}px)`; sessionStorage.__px = x; sessionStorage.__py = y; };
    place(+(sessionStorage.__px || innerWidth * 0.6), +(sessionStorage.__py || innerHeight * 0.55));
    document.addEventListener('mousemove', e => place(e.clientX, e.clientY), true);
    document.addEventListener('mousedown', e => ripple(e.clientX, e.clientY), true);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
"""


class Scene:
    """Collects timestamps on one clock and the video files of each page."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.t0 = time.monotonic()
        self.marks: dict[str, float] = {}
        self.pages: dict[str, tuple[Page, float]] = {}

    def now(self) -> float:
        return time.monotonic() - self.t0

    def mark(self, key: str) -> None:
        self.marks[key] = round(self.now(), 3)
        print(f"  [{self.name}] {key} @ {self.marks[key]:.2f}s")

    def add_page(self, role: str, page: Page) -> None:
        self.pages[role] = (page, self.now())


class Recorder:
    def __init__(self, seed: dict) -> None:
        self.seed = seed
        self.api = httpx.Client(base_url=BASE_URL, timeout=60)
        self.manifest_path = CLIPS_DIR / "manifest.json"
        self.manifest = json.loads(self.manifest_path.read_text()) if self.manifest_path.exists() else {}
        self.mouse_pos: dict[int, tuple[float, float]] = {}

    # ---------------------------------------------------------------- contexts
    def _context(self, browser, user: dict, phone: bool, scene: Scene) -> BrowserContext:
        video_dir = CLIPS_DIR / "raw" / scene.name
        video_dir.mkdir(parents=True, exist_ok=True)
        if phone:
            ctx = browser.new_context(
                viewport=PHONE, device_scale_factor=2, is_mobile=True, has_touch=True,
                record_video_dir=str(video_dir), record_video_size=PHONE_VIDEO, accept_downloads=True,
                user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                           "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            )
        else:
            ctx = browser.new_context(viewport=DESKTOP, record_video_dir=str(video_dir),
                                      record_video_size=DESKTOP, accept_downloads=True)
        storage = {"smartclass_user": user, f"smartclass_{user['role']}": user,
                   "smartclass_forum_course": self.seed["course_id"]}
        ctx.add_init_script("".join(
            f"localStorage.setItem({json.dumps(k)}, {json.dumps(v if isinstance(v, str) else json.dumps(v))});"
            for k, v in storage.items()))
        ctx.add_init_script(POINTER_JS % {"touch": "true" if phone else "false"})
        return ctx

    def open_pages(self, browser, scene: Scene, desktop_path: str | None, phone_path: str | None) -> dict[str, Page]:
        pages: dict[str, Page] = {}
        if desktop_path is not None:
            ctx = self._context(browser, self.seed["lecturer"], False, scene)
            page = ctx.new_page()
            scene.add_page("desktop", page)
            page.goto(BASE_URL + desktop_path)
            pages["desktop"] = page
        if phone_path is not None:
            ctx = self._context(browser, self.seed["phone_student"], True, scene)
            page = ctx.new_page()
            scene.add_page("phone", page)
            page.goto(BASE_URL + phone_path)
            pages["phone"] = page
        for page in pages.values():
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(700)
        return pages

    def finish(self, scene: Scene) -> None:
        clips = {}
        for role, (page, offset) in scene.pages.items():
            video = page.video
            page.context.close()
            src = Path(video.path())
            dst = CLIPS_DIR / f"{scene.name}-{role}.webm"
            dst.unlink(missing_ok=True)
            src.replace(dst)
            clips[role] = {"file": dst.name, "offset": round(offset, 3)}
        self.manifest[scene.name] = {"clips": clips, "marks": scene.marks}
        self.manifest_path.write_text(json.dumps(self.manifest, indent=2))

    # ---------------------------------------------------------------- gestures
    def click(self, page: Page, selector: str, pause: float = 0.25) -> None:
        loc = page.locator(selector).first
        loc.scroll_into_view_if_needed()
        box = self._settled_box(page, selector)
        height = page.viewport_size["height"]
        # Sticky headers cover the top of the page, so bring hidden targets to the middle.
        if box["y"] < 130 or box["y"] + box["height"] > height - 20:
            loc.evaluate("el => el.scrollIntoView({behavior: 'smooth', block: 'center'})")
            page.wait_for_timeout(300)
            box = self._settled_box(page, selector)
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        start = self.mouse_pos.get(id(page), (DESKTOP["width"] * 0.6, DESKTOP["height"] * 0.55))
        dist = ((x - start[0]) ** 2 + (y - start[1]) ** 2) ** 0.5
        page.mouse.move(x, y, steps=max(12, int(dist / 22)))
        self.mouse_pos[id(page)] = (x, y)
        page.wait_for_timeout(int(pause * 1000))
        page.mouse.down()
        page.wait_for_timeout(70)
        page.mouse.up()

    @staticmethod
    def _settled_box(page: Page, selector: str) -> dict:
        """Bounding box once smooth scrolling has stopped moving the element."""
        loc = page.locator(selector).first
        box = loc.bounding_box()
        for _ in range(30):
            page.wait_for_timeout(60)
            nxt = loc.bounding_box()
            if nxt == box:
                return box
            box = nxt
        return box

    def hover_to(self, page: Page, selector: str) -> None:
        box = self._settled_box(page, selector)
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        start = self.mouse_pos.get(id(page), (DESKTOP["width"] * 0.6, DESKTOP["height"] * 0.55))
        dist = ((x - start[0]) ** 2 + (y - start[1]) ** 2) ** 0.5
        page.mouse.move(x, y, steps=max(12, int(dist / 22)))
        self.mouse_pos[id(page)] = (x, y)

    @staticmethod
    def tap(page: Page, selector: str) -> None:
        page.locator(selector).first.tap()

    @staticmethod
    def scroll_to(page: Page, selector: str, block: str = "center", wait: float = 0.9) -> None:
        page.locator(selector).first.evaluate(f"el => el.scrollIntoView({{behavior: 'smooth', block: '{block}'}})")
        page.wait_for_timeout(int(wait * 1000))

    @staticmethod
    def scroll_by(page: Page, dy: int, wait: float = 0.9) -> None:
        page.evaluate(f"window.scrollBy({{top: {dy}, behavior: 'smooth'}})")
        page.wait_for_timeout(int(wait * 1000))

    @staticmethod
    def type_into(page: Page, selector: str, text: str, delay: int = 45) -> None:
        page.locator(selector).first.press_sequentially(text, delay=delay)

    def in_background(self, fn, *args) -> threading.Thread:
        t = threading.Thread(target=fn, args=args, daemon=True)
        t.start()
        return t

    # ---------------------------------------------------------------- scenes
    def scene_checkin(self, browser) -> None:
        sc = Scene("checkin")
        p = self.open_pages(browser, sc, "/lecturer_dashboard", "/student_dashboard")
        d, ph = p["desktop"], p["phone"]
        d.click("button[data-tab='attendance']")
        d.wait_for_timeout(400)
        self.scroll_to(d, "#trigger-checkin-qr-btn", block="center", wait=0.9)
        sc.mark("start")
        d.wait_for_timeout(500)
        self.click(d, "#trigger-checkin-qr-btn")
        d.wait_for_selector("#checkin-qr-canvas img, #checkin-qr-canvas canvas", state="attached")
        link = d.get_attribute("#checkin-direct-link", "href")
        path = link.split("://", 1)[1].split("/", 1)[1]
        d.wait_for_timeout(1000)
        sc.mark("scan")
        ph.goto(f"{BASE_URL}/{path}")
        ph.wait_for_selector("#checkin-submit-btn", state="visible")
        ph.wait_for_timeout(900)
        self.tap(ph, "#checkin-submit-btn")
        sc.mark("checked_in")
        d.wait_for_selector("text=Noa Bergman", timeout=10000)
        d.wait_for_timeout(300)
        self.scroll_to(d, "text=Noa Bergman", wait=1.2)
        d.wait_for_timeout(1200)
        sc.mark("end")
        self.finish(sc)

    def _poll_votes(self, poll_prompt: str, plan: list[str], delay: float) -> None:
        session_id = self.seed["session_id"]
        poll = None
        for _ in range(50):
            polls = self.api.get(f"/api/poll/{session_id}").json()
            poll = next((x for x in polls if x["prompt"] == poll_prompt), None)
            if poll:
                break
            time.sleep(0.1)
        voters = [s for s in STUDENTS if s["id"] != PHONE_STUDENT["id"]]
        for student, option in zip(voters, plan):
            time.sleep(delay)
            self.api.post("/api/poll/vote", json={"poll_id": poll["poll_id"], "selected_option": option,
                                                  "student_id": student["id"]})

    def scene_poll(self, browser) -> None:
        sc = Scene("poll")
        d = self.open_pages(browser, sc, "/lecturer_dashboard", None)["desktop"]
        prompt = "Ready to use Strategy in this week's homework?"
        sc.mark("start")
        d.wait_for_timeout(500)
        self.click(d, "#poll-prompt")
        self.type_into(d, "#poll-prompt", prompt, delay=26)
        d.fill("#poll-opt-1", "Yes, let's go")
        d.fill("#poll-opt-2", "One more example")
        d.fill("#poll-opt-3", "Not yet")
        d.wait_for_timeout(500)
        plan = ["Yes, let's go", "Yes, let's go", "One more example", "Yes, let's go", "Not yet",
                "Yes, let's go", "One more example", "Yes, let's go", "Yes, let's go", "One more example"]
        voter = self.in_background(self._poll_votes, prompt, plan, 0.32)
        self.click(d, "#poll-create-form button[type=submit]")
        sc.mark("broadcast")
        voter.join()
        d.wait_for_timeout(300)
        sc.mark("all_votes")
        d.wait_for_timeout(1300)
        sc.mark("end")
        self.finish(sc)

    def _quiz_answers(self, token: str, answers: list[str], delay: float) -> None:
        voters = [s for s in STUDENTS if s["id"] != PHONE_STUDENT["id"]]
        for student, option in zip(voters, answers):
            time.sleep(delay)
            self.api.post("/api/quiz/submit", json={"token": token, "student_id": student["id"],
                                                    "full_name": student["name"], "selected_option": option})

    def scene_quiz(self, browser) -> None:
        sc = Scene("quiz")
        p = self.open_pages(browser, sc, "/lecturer_dashboard", "/student_dashboard")
        d, ph = p["desktop"], p["phone"]
        sc.mark("start")
        d.wait_for_timeout(400)
        self.click(d, "#launch-next-question-btn")
        d.wait_for_selector("#active-qr-panel:not(.hidden)")
        link = d.get_attribute("#qr-direct-link", "href")
        token = link.rstrip("/").rsplit("/", 1)[1]
        sc.mark("launched")
        d.wait_for_timeout(900)
        ph.goto(f"{BASE_URL}/s/{token}")
        ph.wait_for_selector("#quiz-options-container label")
        ph.wait_for_timeout(500)
        answers = ["B", "B", "A", "B", "B", "D", "B", "C", "B", "B"]
        bg = self.in_background(self._quiz_answers, token, answers, 0.3)
        self.scroll_to(ph, "#quiz-card", block="start", wait=0.6)
        self.tap(ph, "#quiz-options-container label:nth-child(2)")
        ph.wait_for_timeout(700)
        self.tap(ph, "#quiz-submit-form button[type=submit]")
        ph.wait_for_selector("#quiz-result-banner:not(.hidden)")
        sc.mark("answered")
        bg.join()
        d.wait_for_timeout(300)
        sc.mark("all_answers")
        d.wait_for_timeout(1400)
        sc.mark("end")
        self.finish(sc)

    # ---------------------------------------------------------------- stored AI results
    # The real LLM output is made before recording (pregen.py). On camera the form submits are
    # answered from it after a short "in progress" pause, instead of waiting minutes per call.
    IN_PROGRESS_SECONDS = 2.5

    def stored_summary(self, filename: str) -> dict:
        rows = [s for s in self.api.get("/api/ai/summaries").json() if s["filename"] == filename]
        if not rows:
            raise SystemExit(f"No stored summary for {filename}: run pregen.py first.")
        latest = max(rows, key=lambda s: s["created_at"])
        mode = "offline"
        last_line = latest["markdown_summary"].strip().splitlines()[-1]
        if last_line.startswith("*Generated by "):
            mode = last_line.removeprefix("*Generated by ").rstrip("*")
        return {"summary_id": latest["id"], "filename": filename, "markdown_summary": latest["markdown_summary"],
                "course_id": self.seed["course_id"], "transcription_available": True, "source_mode": "vtt",
                "summary_mode": mode}

    def stored_reviews(self) -> dict:
        latest: dict[str, dict] = {}
        for r in sorted(self.api.get("/api/ai/reviews").json(), key=lambda r: r["created_at"]):
            latest[r["repo_url"]] = r
        missing = [u for u in HOMEWORK_REPOS if u not in latest]
        if missing:
            raise SystemExit(f"No stored review for {missing}: run pregen.py first.")
        reviews = [latest[u] for u in HOMEWORK_REPOS]
        return {"count": len(reviews), "reviews": reviews}

    def answer_from_store(self, page: Page, path: str, body: dict, delay: float | None = None) -> None:
        pause = self.IN_PROGRESS_SECONDS if delay is None else delay

        def handler(route) -> None:
            time.sleep(pause)  # the browser keeps rendering the in-progress state
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

        page.route(f"**{path}", handler)

    def scene_summary(self, browser) -> None:
        sc = Scene("summary")
        d = self.open_pages(browser, sc, "/lecturer_dashboard", None)["desktop"]
        self.answer_from_store(d, "/api/ai/summarize-lecture", self.stored_summary("week-6-strategy-pattern.vtt"))
        d.click("button[data-tab='ai-studio']")
        d.wait_for_timeout(500)
        # Off camera (before "start"): the lecturer opens last run's stored reviews, so the
        # homework panel next to the summary shows real results instead of its empty state.
        d.click("#hw-show-stored")
        d.wait_for_selector("#hw-review-results table", timeout=30_000)
        d.wait_for_timeout(TOAST_CLEAR_MS)
        sc.mark("start")
        self.hover_to(d, "#lecture-upload-form label")
        d.wait_for_timeout(300)
        d.set_input_files("#lecture-upload-input", str(ASSETS_DIR / "week-6-strategy-pattern.vtt"))
        d.wait_for_timeout(700)
        self.click(d, "#lecture-upload-form button[type=submit]")
        sc.mark("submitted")
        d.wait_for_selector("#summary-output h3, #summary-output strong", timeout=30_000)
        sc.mark("summary_ready")
        d.wait_for_timeout(600)
        self.scroll_to(d, "#summary-output", block="center", wait=1.0)
        d.wait_for_timeout(1500)
        sc.mark("to_forum")
        d.goto(f"{BASE_URL}/forum")
        d.wait_for_selector("article[data-post-id]")
        d.wait_for_timeout(700)
        sc.mark("forum_ready")
        self.scroll_by(d, 260, wait=1.2)
        d.wait_for_timeout(1300)
        sc.mark("end")
        self.finish(sc)

    def scene_homework(self, browser) -> None:
        sc = Scene("homework")
        d = self.open_pages(browser, sc, "/lecturer_dashboard", None)["desktop"]
        self.answer_from_store(d, "/api/ai/review-homework", self.stored_reviews())
        self.answer_from_store(d, "/api/ai/summarize-lecture", self.stored_summary("week-6-strategy-pattern.vtt"),
                               delay=0)
        d.click("button[data-tab='ai-studio']")
        d.wait_for_timeout(300)
        # Off camera (before "start"): today's summary is already in the summary panel, as it
        # would be right after the previous scene, instead of that panel's empty state.
        d.set_input_files("#lecture-upload-input", str(ASSETS_DIR / "week-6-strategy-pattern.vtt"))
        d.click("#lecture-upload-form button[type=submit]")
        d.wait_for_selector("#summary-output strong", timeout=30_000)
        d.wait_for_timeout(TOAST_CLEAR_MS)
        self.scroll_to(d, "#hw-review-form", block="center", wait=0.8)
        sc.mark("start")
        self.click(d, "#hw-repo-urls")
        self.type_into(d, "#hw-repo-urls", HOMEWORK_REPOS[0] + "\n", delay=22)
        for url in HOMEWORK_REPOS[1:]:
            self.type_into(d, "#hw-repo-urls", url + "\n", delay=8)
        self.click(d, "#hw-review-form button[type=submit]")
        sc.mark("submitted")
        d.wait_for_selector("#hw-review-results table", timeout=30_000)
        sc.mark("results")
        d.wait_for_timeout(500)
        self.scroll_to(d, "#hw-review-results", block="center", wait=1.3)
        d.wait_for_timeout(2200)
        sc.mark("end")
        self.finish(sc)

    def scene_forum(self, browser) -> None:
        sc = Scene("forum")
        p = self.open_pages(browser, sc, "/forum", "/forum")
        d, ph = p["desktop"], p["phone"]
        thread = "Strategy vs. State"
        for page in (d, ph):
            page.wait_for_selector(f"article:has-text('{thread}')")
        self.scroll_to(d, f"article:has-text('{thread}')", block="center", wait=0.8)
        self.scroll_to(ph, f"article:has-text('{thread}') form[data-role=reply-form]", block="center", wait=0.8)
        sc.mark("start")
        d.wait_for_timeout(400)
        reply_input = f"article:has-text('{thread}') form[data-role=reply-form] input[name=content]"
        self.tap(ph, reply_input)
        ph.wait_for_timeout(300)
        self.type_into(ph, reply_input, "So with Strategy the client chooses. Got it!", delay=40)
        ph.wait_for_timeout(300)
        self.tap(ph, f"article:has-text('{thread}') form[data-role=reply-form] button[type=submit]")
        sc.mark("sent")
        d.wait_for_selector("text=So with Strategy the client chooses", timeout=10000)
        d.wait_for_timeout(500)
        self.scroll_to(d, "text=So with Strategy the client chooses", block="center", wait=1.0)
        # A classmate answers a moment later, live on both screens.
        lea = next(s for s in STUDENTS if s["id"] == "stu-lea")
        self.api.post(f"/api/posts/{self.seed['thread_ids'][0]}/comments",
                      json={"author_id": lea["id"], "content": "Same here, the diagram made it click."})
        d.wait_for_timeout(1800)
        sc.mark("end")
        self.finish(sc)

    def scene_attendance(self, browser) -> None:
        sc = Scene("attendance")
        d = self.open_pages(browser, sc, "/lecturer_dashboard", None)["desktop"]
        d.click("button[data-tab='attendance']")
        d.wait_for_timeout(500)
        sc.mark("start")
        self.hover_to(d, "#count-photo-label")
        d.wait_for_timeout(250)
        d.set_input_files("#count-photo-input", str(ASSETS_DIR / "class-photo.jpg"))
        d.wait_for_timeout(500)
        self.click(d, "#count-photo-form button[type=submit]")
        sc.mark("counting")
        d.wait_for_selector("#count-photo-img:not(.hidden)", timeout=60000)
        sc.mark("counted")
        d.wait_for_timeout(400)
        self.scroll_to(d, "#count-photo-img", block="center", wait=1.2)
        d.wait_for_timeout(1800)
        self.scroll_to(d, "#stop-export-btn", block="center", wait=0.9)
        sc.mark("export")
        self.click(d, "#stop-export-btn")
        d.wait_for_selector("#session-report-modal:not(.hidden)", timeout=20000)
        d.wait_for_timeout(2200)
        sc.mark("end")
        self.finish(sc)


# Recording order matters: attendance ends the session, so it runs last.
SCENES = ["checkin", "poll", "quiz", "summary", "homework", "forum", "attendance"]


TOAST_CLEAR_MS = 4800  # ui.js removes a toast after 4.2 s + a 0.3 s fade
OFFLINE_SUMMARY_MARKER = "Summary derived from"  # first bullet of the app's non-LLM summary


def check_llm_output(api: httpx.Client) -> None:
    """Stop if the app fell back to its offline modes (bad key, quota, network...)."""
    problems = []
    # Latest review per repository: that is the run the homework scene shows (it may be re-recorded).
    latest_reviews: dict[str, dict] = {}
    for r in sorted(api.get("/api/ai/reviews").json(), key=lambda r: r["created_at"]):
        latest_reviews[r["submission_label"]] = r
    reviews = list(latest_reviews.values())
    offline = [r["submission_label"] for r in reviews if r.get("analysis_mode") != "llm"]
    if not reviews or offline:
        problems.append(f"homework reviews not produced by the LLM: {offline or 'none recorded'}")
    summaries = api.get("/api/ai/summaries").json()
    latest = next((s for s in summaries if s["filename"].startswith("week-6")), None)
    if latest is None or OFFLINE_SUMMARY_MARKER in latest["markdown_summary"]             or "AI summary failed" in latest["markdown_summary"]:
        problems.append("week-6 lecture summary is the offline (non-LLM) version")
    if problems:
        raise SystemExit("--llm was requested but: " + "; ".join(problems)
                         + ". Check the key and the container logs (docker logs loomed-promo).")
    print("LLM output confirmed for the summary and homework scenes.")


def main(selected: list[str], require_llm: bool = False) -> None:
    seed = json.loads((WORK_DIR / "seed.json").read_text())
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    rec = Recorder(seed)
    random.seed(3)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name in SCENES:
            if selected and name not in selected:
                continue
            print(f"Recording {name}...")
            getattr(rec, f"scene_{name}")(browser)
        browser.close()
    if require_llm:
        check_llm_output(rec.api)
    print(f"Clips in {CLIPS_DIR}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--llm"]
    main(args, require_llm="--llm" in sys.argv)
