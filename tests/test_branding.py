"""Checks that the product is presented as "Loomed" everywhere a user can see it."""

import re

import pytest

from app.config import STATIC_DIR

PAGES = ["login.html", "lecturer_dashboard.html", "student_dashboard.html", "forum.html"]


def test_health_reports_loomed(client):
    body = client.get("/api/health").json()
    assert body["app"] == "Loomed"


def test_openapi_title_is_loomed(client):
    assert client.get("/openapi.json").json()["info"]["title"] == "Loomed"


@pytest.mark.parametrize("filename", PAGES)
def test_page_title_favicon_and_logo(filename):
    html = (STATIC_DIR / filename).read_text(encoding="utf-8")
    assert re.search(r"<title>Loomed — [^<]+</title>", html)
    assert '<link rel="icon" type="image/svg+xml" href="/static/img/loomed-mark.svg"' in html
    assert 'src="/static/img/loomed-mark.svg"' in html
    # The old product name must not be visible; internal smartclass_* keys are allowed.
    assert not re.search(r"smart ?class(?![_a-z]|Socket)", html, re.IGNORECASE)


def test_logo_file_is_served(client):
    res = client.get("/static/img/loomed-mark.svg")
    assert res.status_code == 200
    assert "image/svg+xml" in res.headers["content-type"]
