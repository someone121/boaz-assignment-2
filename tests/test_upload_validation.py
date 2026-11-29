"""Upload validation, the no-fabricated-count rule for the person detector, and near-copy detection."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.config import settings
from app.models import ForumPost, LectureSummary
from app.services.ai_service import AIServiceAgent
from app.services.attendance_service import attendance_manager
from app.services.code_similarity import normalize_tokens, similarity_matrix, similarity_tier
from tests.conftest import MP4_BYTES, image_bytes, start_session

FIXTURE_REPOS = Path(__file__).parent / "fixtures" / "dummy" / "repos"
CLASS_PHOTO = Path(__file__).parent / "fixtures" / "dummy" / "photos" / "class-photo-test.jpg"
EXE_BYTES = b"MZ\x90\x00\x03\x00\x00\x00 TEST DATA: not a real program" + bytes(64)


# ---------------------------------------------------------------- 1. never fabricate a count
@pytest.mark.parametrize("endpoint", ["/api/attendance/count-photo", "/api/attendance/frame"])
def test_text_file_named_jpg_is_400(client, endpoint):
    data = {"session_id": start_session(client), "interval_seconds": "5"} if endpoint.endswith("frame") else None
    res = client.post(endpoint, data=data, files={"file": ("class.jpg", b"TEST DATA: text, not an image", "image/jpeg")})
    assert res.status_code == 400
    assert res.json()["detail"] == "Invalid or unreadable image"


def test_mock_detector_needs_the_flag(client, monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_MOCK_DETECTOR", False)
    res = client.post("/api/attendance/count-photo", files={"file": ("class.jpg", image_bytes(), "image/jpeg")})
    assert res.status_code == 503 and "count" not in res.json()


def test_mock_detector_is_labelled_mock(client):
    res = client.post("/api/attendance/count-photo", files={"file": ("class.jpg", image_bytes(), "image/jpeg")})
    assert res.status_code == 200 and res.json()["detector_mode"] == "mock"


def test_ui_marks_mock_counts():
    js = (Path(__file__).parents[1] / "static" / "js" / "lecturer.js").read_text(encoding="utf-8")
    assert 'const MOCK_DETECTOR_BADGE = "Demo detector — not a real count";' in js
    assert js.count('res.detector_mode === "mock"') >= 2  # photo count and frame upload


class _FakeYolo:
    """Stands in for ultralytics.YOLO on hosts without it: two people."""

    def __call__(self, image, classes=None, verbose=False):
        box = SimpleNamespace(xyxy=np.array([[1.0, 2.0, 30.0, 40.0]]), conf=np.array([0.91]))
        return [SimpleNamespace(boxes=[box, box])]


class _FakeCv2:
    IMREAD_COLOR = 1
    FONT_HERSHEY_SIMPLEX = 0

    @staticmethod
    def imdecode(buf, flag):
        return np.zeros((48, 64, 3), dtype=np.uint8)

    @staticmethod
    def rectangle(*_a, **_k):
        return None

    putText = rectangle

    @staticmethod
    def imencode(ext, image):
        return True, np.frombuffer(b"jpeg", dtype=np.uint8)


def test_real_image_uses_yolo_when_loaded(client, monkeypatch):
    tracker = attendance_manager.tracker
    monkeypatch.setattr(settings, "ALLOW_MOCK_DETECTOR", False)
    monkeypatch.setattr(tracker, "_model", _FakeYolo())
    monkeypatch.setattr(tracker, "_cv2", _FakeCv2())
    monkeypatch.setattr(tracker, "_np", np)
    res = client.post("/api/attendance/count-photo", files={"file": ("class.jpg", image_bytes(), "image/jpeg")})
    assert res.status_code == 200
    assert res.json()["detector_mode"] == "yolov8n_photo" and res.json()["count"] == 2


def _have_yolo() -> bool:
    try:
        import cv2  # noqa: F401
        import ultralytics  # noqa: F401
    except ImportError:
        return False
    return True


@pytest.mark.skipif(not _have_yolo(), reason="real YOLO only where ultralytics + OpenCV are installed (Docker image)")
def test_real_yolo_counts_the_test_class_photo(client, monkeypatch):
    tracker = attendance_manager.tracker
    monkeypatch.setattr(tracker, "_initialized", False)
    monkeypatch.setattr(settings, "ALLOW_MOCK_DETECTOR", False)
    res = client.post("/api/attendance/count-photo",
                      files={"file": ("class.jpg", CLASS_PHOTO.read_bytes(), "image/jpeg")})
    assert res.status_code == 200
    assert res.json()["detector_mode"] == "yolov8n_photo" and res.json()["count"] >= 15


# ---------------------------------------------------------------- 2. near-copy detection
def _corpus(name: str) -> str:
    return AIServiceAgent._inspect_directory(FIXTURE_REPOS / name)["code_corpus"]


def test_renamed_near_copy_is_a_likely_copy():
    m = similarity_matrix([_corpus("average-pricing"), _corpus("average-pricing-copy")])
    assert m[0][1] >= 0.85 and similarity_tier(m[0][1]) == "likely_copy"


def test_distinct_repos_stay_below_review_threshold():
    names = ["good-pricing", "average-pricing", "no-readme-pricing", "broken-tests-pricing"]
    m = similarity_matrix([_corpus(n) for n in names])
    pairs = [m[i][j] for i in range(len(names)) for j in range(i + 1, len(names))]
    assert max(pairs) < 0.70, pairs


def test_normalization_ignores_names_comments_and_literals():
    a = "def total(prices):  # sum them\n    return sum(prices) // 2\n"
    tokens = normalize_tokens(a, "calc.py")
    assert tokens == ["def", "ID", "(", "ID", ")", ":", "return", "ID", "(", "ID", ")", "//", "NUM"]  # // kept in Python
    assert normalize_tokens("let x = 'abc'; // note\n/* block */ y++", "a.ts") == [
        "let", "ID", "=", "STR", ";", "ID", "++"]
    snapshot = "--- a.py ---\nx = 1  # c\n--- b.js ---\ny = 2 // c\n"
    assert normalize_tokens(snapshot) == ["ID", "=", "NUM", "ID", "=", "NUM"]
    assert similarity_matrix([a, a.replace("total", "t").replace("prices", "p")])[0][1] == 1.0


def test_tiers():
    assert [similarity_tier(x) for x in (0.9, 0.85, 0.8, 0.7, 0.69)] == [
        "likely_copy", "likely_copy", "review", "review", "none"]


def test_review_payload_has_tier_and_closest_peer(client, monkeypatch):
    from app.services import ai_service as ai_module

    corpora = {"https://github.com/o/a": _corpus("average-pricing"), "https://github.com/o/b": _corpus("average-pricing-copy"),
               "https://github.com/o/c": _corpus("no-readme-pricing")}
    monkeypatch.setattr(ai_module.ai_service, "_fetch_repository_snapshot", lambda url: {
        "fetched": True, "error": None, "file_count": 2, "test_file_count": 1, "readme_length": 50, "loc": 30,
        "language_mix": {".py": 2}, "code_corpus": corpora[url], "prompt_context": "x"})
    reviews = {r["submission_label"]: r for r in
               client.post("/api/ai/review-homework", json={"repo_urls": list(corpora)}).json()["reviews"]}
    assert reviews["a"]["similarity"]["tier"] == "likely_copy" and reviews["a"]["similarity"]["closest_peer"] == "b"
    assert "Likely copy of b" in reviews["a"]["comparative_notes"]
    assert reviews["c"]["similarity"]["tier"] == "none"


# ---------------------------------------------------------------- 3. server-side upload validation
def _forum_counts(db):
    return db.query(ForumPost).count(), db.query(LectureSummary).count()


def test_exe_lecture_upload_is_415_and_nothing_is_posted(client, db):
    before = _forum_counts(db)
    res = client.post("/api/ai/summarize-lecture", files={"file": ("notes.exe", EXE_BYTES, "application/octet-stream")})
    assert res.status_code == 415 and "Unsupported file type '.exe'" in res.json()["detail"]
    assert _forum_counts(db) == before


@pytest.mark.parametrize("endpoint,name,payload", [
    ("/api/ai/summarize-lecture", "lecture.mp3", image_bytes("PNG")),         # an image renamed to .mp3
    ("/api/ai/summarize-lecture", "lecture.vtt", b"TEST DATA without cue timings"),
    ("/api/ai/summarize-lecture", "lecture.txt", EXE_BYTES),                  # a program renamed to .txt
    ("/api/attendance/count-photo", "photo.png", EXE_BYTES),
    ("/api/quiz/upload-excel", "bank.xlsx", b"TEST DATA: text renamed to .xlsx"),
])
def test_renamed_files_are_400(client, db, endpoint, name, payload):
    before = _forum_counts(db)
    res = client.post(endpoint, files={"file": (name, payload, "application/octet-stream")})
    assert res.status_code == 400, res.text
    assert res.json()["detail"].startswith(("Invalid", "Invalid or unreadable"))
    assert _forum_counts(db) == before


def test_renamed_roster_and_frame_video_are_400(client, db):
    course_id = client.get("/api/courses").json()[0]["id"]
    res = client.post(f"/api/courses/{course_id}/import-students", files={"file": ("roster.xlsx", b"not a workbook", "x")})
    assert res.status_code == 400
    res = client.post("/api/attendance/frame", data={"session_id": start_session(client)},
                      files={"file": ("clip.mp4", image_bytes(), "video/mp4")})
    assert res.status_code == 400 and "not a real .mp4" in res.json()["detail"]


def test_wrong_extensions_are_415_everywhere(client):
    course_id = client.get("/api/courses").json()[0]["id"]
    cases = [("/api/attendance/count-photo", "photo.gif"), ("/api/quiz/upload-excel", "bank.xls"),
             (f"/api/courses/{course_id}/import-students", "roster.exe")]
    for endpoint, name in cases:
        res = client.post(endpoint, files={"file": (name, b"TEST DATA", "application/octet-stream")})
        assert res.status_code == 415, (endpoint, res.status_code)


def test_oversize_uploads_are_400(client, db, monkeypatch):
    monkeypatch.setattr(settings, "MAX_IMAGE_UPLOAD_MB", 0.001)  # ~1 KB
    monkeypatch.setattr(settings, "MAX_MEDIA_UPLOAD_MB", 0.001)
    big_image = image_bytes(size=(800, 600))
    res = client.post("/api/attendance/count-photo", files={"file": ("big.jpg", big_image, "image/jpeg")})
    assert res.status_code == 400 and "too large" in res.json()["detail"]
    before = _forum_counts(db)
    res = client.post("/api/ai/summarize-lecture", files={"file": ("long.mp4", MP4_BYTES + bytes(4096), "video/mp4")})
    assert res.status_code == 400 and "too large" in res.json()["detail"]
    assert _forum_counts(db) == before


def test_upload_name_cannot_escape_the_uploads_folder(client, tmp_path):
    res = client.post("/api/ai/summarize-lecture",
                      files={"file": ("../../escape.txt", b"TEST DATA lecture notes", "text/plain")})
    assert res.status_code == 200 and res.json()["filename"] == "escape.txt"
    assert not (tmp_path / "escape.txt").exists() and (tmp_path / "uploads" / "escape.txt").exists()


def test_demo_compose_service_gets_no_test_switches():
    yaml = pytest.importorskip("yaml")
    compose = yaml.safe_load((Path(__file__).parents[1] / "docker-compose.yml").read_text(encoding="utf-8"))
    demo_env = " ".join(compose["services"]["loomed-app"].get("environment", []))
    for name in ("AI_MOCK", "ALLOW_MOCK_DETECTOR", "LOOMED_ENV", "LOOMED_REPO_MIRROR_DIR"):
        assert name not in demo_env, name
    assert compose["services"]["loomed-test"]["profiles"] == ["test"]  # never started by a plain `up`
