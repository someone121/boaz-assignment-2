"""Pre-generate the slow AI output BEFORE recording: lecture summaries and homework reviews.

Real LLM calls can take minutes each (free-tier queueing), so they are not made on camera.
This stage runs inside the promo container (same app code, AI settings and CA as the recording)
and stores the results in the promo DB. The summary and homework scenes then show them.

    python promo/scripts/pregen.py --llm             # needs the promo server up (server.py --llm) and seed.py done
    python promo/scripts/pregen.py --llm --fresh-ai  # ignore cached LLM results and call the model again

Before a live class demo, the same script fills the real app (docker compose, container "loomed"):

    python promo/scripts/pregen.py --llm --container loomed --course <COURSE_ID> \
        --summary path/to/lecture.vtt --repo https://github.com/org/repo-a --repo https://github.com/org/repo-b

The summary is posted to that course's forum and the reviews are stored as one cohort; the lecturer
dashboard shows them with "Show stored reviews".

Successful LLM results are cached in promo/.work/pregen/ (gitignored), keyed by repo/file and model,
so a rerun resumes: repos that already have a successful LLM review are skipped. With --llm, a repo
or summary that still fails after the app's retries stops the build with its name; an llm_error
result is never stored for the video. Without --llm everything uses the app's offline modes.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

PREGEN_TIMEOUT_SECONDS = 30 * 60
IN_CONTAINER = Path("/app/app").is_dir()

# Summaries posted to the course forum. Week 5 is backdated a week so it sits below the newer threads.
SUMMARIES = [("week-5-observer-pattern.vtt", 7), ("week-6-strategy-pattern.vtt", 0)]


# ---------------------------------------------------------------- host side
def _docker(*args: str) -> None:
    subprocess.run(["docker", *args], check=True, timeout=120, capture_output=True)


def main(llm: bool, fresh: bool = False) -> None:
    """Promo: the promo container and seed.json. Demo: --container NAME --course ID [--summary F] [--repo URL]."""
    from common import CONTAINER, HOMEWORK_REPOS, WORK_DIR

    container = (_arg_values(sys.argv, "--container") or [CONTAINER])[0]
    promo = container == CONTAINER
    if promo:
        cache = WORK_DIR / "pregen"  # bind-mounted at /promo/pregen, survives server restarts
        if fresh:
            shutil.rmtree(cache, ignore_errors=True)
        cache.mkdir(parents=True, exist_ok=True)
        seed = json.loads((WORK_DIR / "seed.json").read_text())
        session, course = seed["session_id"], seed["course_id"]
        summaries = [name for name, _ in SUMMARIES]
        repos = HOMEWORK_REPOS
        script = "/promo/scripts/pregen.py"
        extra = ["--assets", "/promo/scripts/assets", "--cache", "/promo/pregen", "--promo"]
    else:
        course = (_arg_values(sys.argv, "--course") or [""])[0]
        if not course:
            raise SystemExit("--container needs --course <COURSE_ID> (see GET /api/courses).")
        session = (_arg_values(sys.argv, "--session") or [""])[0]
        files = [Path(f).resolve() for f in _arg_values(sys.argv, "--summary")]
        repos = _arg_values(sys.argv, "--repo")
        for f in files:
            if not f.is_file():
                raise SystemExit(f"Summary file not found: {f}")
        base = "/tmp/loomed-pregen"
        _docker("exec", container, "mkdir", "-p", f"{base}/assets", f"{base}/cache")
        if fresh:
            _docker("exec", container, "sh", "-c", f"rm -f {base}/cache/*.json")
        _docker("cp", str(Path(__file__).resolve()), f"{container}:{base}/pregen.py")
        for f in files:
            _docker("cp", str(f), f"{container}:{base}/assets/{f.name}")
        summaries = [f.name for f in files]
        script = f"{base}/pregen.py"
        extra = ["--assets", f"{base}/assets", "--cache", f"{base}/cache"]

    args = ["docker", "exec", "-e", "PYTHONUNBUFFERED=1", container, "python", script, "--worker",
            "--course", course, *extra]
    args += ["--session", session] if session else []
    args += ["--llm"] if llm else []
    for name in summaries:
        args += ["--summary", name]
    for url in repos:
        args += ["--repo", url]
    started = time.monotonic()
    proc = subprocess.run(args, timeout=PREGEN_TIMEOUT_SECONDS)  # output streams to this terminal
    if proc.returncode != 0:
        raise SystemExit(f"Pre-generation stopped (exit {proc.returncode}); see the messages above.")
    print(f"Pre-generation done in {time.monotonic() - started:.0f}s")


# ---------------------------------------------------------------- container side
def _arg_values(argv: list[str], flag: str) -> list[str]:
    return [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == flag]


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def worker(argv: list[str]) -> None:
    sys.path.insert(0, "/app")
    from app.database import SessionLocal
    from app.models import Course, ForumPost, HomeworkReview, LectureSummary
    from app.services.ai_service import ai_service
    from app.services.llm import get_llm

    llm_mode = "--llm" in argv
    session_id = (_arg_values(argv, "--session") or [None])[0]
    course_id = _arg_values(argv, "--course")[0]
    repos = _arg_values(argv, "--repo")
    cache = Path(_arg_values(argv, "--cache")[0])
    assets = Path(_arg_values(argv, "--assets")[0])
    backdate = dict(SUMMARIES) if "--promo" in argv else {}
    summaries = [(name, backdate.get(name, 0)) for name in _arg_values(argv, "--summary")]

    if not llm_mode:  # offline run: never call a provider, even if one is configured
        import app.services.ai_service as ai_module

        ai_module.get_llm = lambda: None
    llm = get_llm() if llm_mode else None
    if llm_mode and llm is None:
        raise SystemExit("--llm but the container has no AI provider configured.")
    label = llm.label if (llm_mode and llm) else "offline"
    print(f"Pre-generating with {label}", flush=True)
    db = SessionLocal()
    course = db.get(Course, course_id)
    if course is None:
        raise SystemExit(f"Course {course_id} not found in this app's database.")
    course_name = course.name

    # ---- lecture summaries
    for filename, days_ago in summaries:
        if db.query(LectureSummary).filter(LectureSummary.filename == filename).first():
            print(f"summary {filename}: already in the DB, skipped", flush=True)
            continue
        cache_file = cache / f"summary-{Path(filename).stem}.json"
        cached = _load(cache_file) if llm_mode else None
        if cached and cached.get("mode") == label:
            markdown, mode = cached["markdown"], cached["mode"]
            print(f"summary {filename}: cached LLM result reused", flush=True)
        else:
            t0 = time.monotonic()
            print(f"summary {filename}: generating...", flush=True)
            source = assets / filename
            transcript, available, _ = ai_service.extract_transcript(filename, source)
            if llm_mode:
                markdown, mode = ai_service._generate_summary_markdown(filename, transcript, available)
                if mode != label:
                    raise SystemExit(f"summary {filename} FAILED ({mode}); nothing stored. "
                                     "Check `docker logs loomed-promo` and rerun to resume.")
                _save(cache_file, {"markdown": markdown, "mode": mode})
            else:
                markdown, mode = ai_service._generate_summary_markdown(filename, transcript, available)
            print(f"summary {filename}: done ({mode}) in {time.monotonic() - t0:.0f}s", flush=True)

        upload = Path("/app/uploads") / filename
        upload.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(assets / filename, upload)
        original = ai_service._generate_summary_markdown
        ai_service._generate_summary_markdown = lambda *_a, **_k: (markdown, mode)
        try:
            summary, post = ai_service.summarize_lecture(db, filename, upload, session_id=session_id,
                                                         course_name=course_name, course_id=course_id)
        finally:
            ai_service._generate_summary_markdown = original
        if days_ago:
            for row in (db.get(LectureSummary, summary.id), db.get(ForumPost, post.id)):
                row.created_at = row.created_at - timedelta(days=days_ago)
            db.commit()
        print(f"summary {filename}: stored in the course forum", flush=True)

    # ---- homework reviews (sequential; each LLM call has the app's backoff)
    def latest_ok(url: str) -> bool:
        row = (db.query(HomeworkReview).filter(HomeworkReview.repo_url == url)
               .order_by(HomeworkReview.created_at.desc()).first())
        return bool(row and row.analysis_mode == ("llm" if llm_mode else row.analysis_mode)
                    and (not llm_mode or row.ai_model == label))

    if not repos:
        db.close()
        return
    if all(latest_ok(u) for u in repos):
        print("homework reviews: already in the DB, skipped", flush=True)
        db.close()
        return

    evaluations: dict[str, dict] = {}
    for i, url in enumerate(repos, start=1):
        name = url.rstrip("/").split("/")[-1]
        cache_file = cache / f"review-{name}.json"
        cached = _load(cache_file) if llm_mode else None
        if cached and cached.get("repo_url") == url and cached.get("ai_model") == label \
                and cached.get("evaluation", {}).get("analysis_mode") == "llm":
            evaluations[url] = cached["evaluation"]
            print(f"[{i}/{len(repos)}] {name}: successful LLM review cached, skipped", flush=True)
            continue
        t0 = time.monotonic()
        print(f"[{i}/{len(repos)}] {name}: cloning + reviewing...", flush=True)
        snapshot = ai_service._fetch_repository_snapshot(url)
        evaluation = ai_service._evaluate_single_repo(name, url, snapshot)
        took = time.monotonic() - t0
        if llm_mode and evaluation["analysis_mode"] != "llm":
            raise SystemExit(f"[{i}/{len(repos)}] {name} FAILED after retries ({evaluation['analysis_mode']}): "
                             f"{evaluation['ood_feedback'][:300]}\nNothing stored for it. Rerun to resume "
                             f"(the {i - 1} earlier repo(s) are cached).")
        evaluation.pop("parse_attempts", None)
        evaluations[url] = evaluation
        if llm_mode:
            _save(cache_file, {"repo_url": url, "ai_model": label, "evaluation": evaluation})
        print(f"[{i}/{len(repos)}] {name}: {evaluation['analysis_mode']} score {evaluation['score']} "
              f"in {took:.0f}s", flush=True)

    # Store the cohort as one batch (similarity + percentiles), reusing the evaluations above.
    original = ai_service._evaluate_single_repo
    ai_service._evaluate_single_repo = lambda _label, url, _snap: dict(evaluations[url])
    try:
        reviews = ai_service.review_homework(db, repos, session_id=session_id)
    finally:
        ai_service._evaluate_single_repo = original
    print("homework reviews stored: " + ", ".join(f"{r.submission_label} {r.score}" for r in reviews), flush=True)
    db.close()


if __name__ == "__main__":
    if "--worker" in sys.argv:
        if not IN_CONTAINER:
            raise SystemExit("--worker runs inside a Loomed container (python promo/scripts/pregen.py --llm).")
        worker(sys.argv)
    else:
        main(llm="--llm" in sys.argv, fresh="--fresh-ai" in sys.argv)
