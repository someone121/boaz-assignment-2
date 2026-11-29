"""Phone address for QR codes: validation, persistence, LAN candidates and the QR URL builder."""

import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import settings
from app.services.public_url import build_qr_url, lan_candidates, normalize_public_base_url
from tests.conftest import DEFAULT_LECTURER_ID, login_student

STATIC_JS = Path(__file__).parents[1] / "static" / "js"


# ---------------------------------------------------------------- validation
@pytest.mark.parametrize("raw,expected", [
    ("http://192.168.1.42:8000", "http://192.168.1.42:8000"),
    ("HTTP://192.168.1.42:8000/", "http://192.168.1.42:8000"),
    ("https://abc-def.trycloudflare.com", "https://abc-def.trycloudflare.com"),
    ("http://Classroom-PC.local:8000", "http://classroom-pc.local:8000"),
    ("http://[fe80::1]:8000", "http://[fe80::1]:8000"),
    ("  http://10.0.0.5:8000  ", "http://10.0.0.5:8000"),
    ("", ""),
])
def test_valid_addresses_are_normalized(raw, expected):
    assert normalize_public_base_url(raw) == expected


@pytest.mark.parametrize("raw", [
    "ftp://192.168.1.42", "192.168.1.42:8000", "http://192.168.1.42:8000/lecturer_dashboard",
    "http://192.168.1.42:8000?x=1", "http://user:pw@192.168.1.42", "http://192.168.1.42:70000",
    "http://192.168.1.42:abc", "http://bad_host!:8000", "http://-x.example", "javascript:alert(1)",
])
def test_invalid_addresses_are_rejected(raw):
    with pytest.raises(ValueError):
        normalize_public_base_url(raw)


# ---------------------------------------------------------------- QR URL builder
@pytest.mark.parametrize("base,path,expected", [
    ("http://192.168.1.42:8000", "/s/q1_abc", "http://192.168.1.42:8000/s/q1_abc"),
    ("http://192.168.1.42:8000/", "/checkin/att_x", "http://192.168.1.42:8000/checkin/att_x"),
    ("https://t.trycloudflare.com", "s/q1", "https://t.trycloudflare.com/s/q1"),
])
def test_build_qr_url(base, path, expected):
    assert build_qr_url(base, path) == expected


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_js_qr_url_builder_matches_python(tmp_path):
    """The dashboard's buildQrUrl() (static/js/ui.js) must give the same URLs as the Python builder."""
    ui = (STATIC_JS / "ui.js").read_text(encoding="utf-8")
    (tmp_path / "ui.mjs").write_text(ui, encoding="utf-8")
    script = tmp_path / "check.mjs"
    script.write_text(
        "const { buildQrUrl } = await import('./ui.mjs');\n"
        "console.log(JSON.stringify([buildQrUrl('http://192.168.1.42:8000/', '/s/q1'),"
        " buildQrUrl('https://t.trycloudflare.com', 'checkin/a'), buildQrUrl('', '/s/q1')]));\n",
        encoding="utf-8",
    )
    out = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == (
        '["http://192.168.1.42:8000/s/q1","https://t.trycloudflare.com/checkin/a","/s/q1"]'
    )


# ---------------------------------------------------------------- candidates + endpoints
def test_lan_candidates_skip_invalid_and_link_local(monkeypatch):
    monkeypatch.setattr(settings, "HOST_LAN_IPS", "192.168.1.42, 10.0.0.7;169.254.3.4 127.0.0.1 not-an-ip 192.168.1.42")
    assert lan_candidates() == ["http://192.168.1.42:8000", "http://10.0.0.7:8000"]


def test_get_config_lists_env_address_and_candidates(client, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "http://192.168.1.42:8000")
    monkeypatch.setattr(settings, "HOST_LAN_IPS", "192.168.1.42,10.0.0.7")
    body = client.get("/api/config").json()
    assert body["public_base_url"] == "http://192.168.1.42:8000"
    assert body["candidates"] == ["http://192.168.1.42:8000", "http://10.0.0.7:8000"]
    assert "demo_mode" in body


def _set(client, user_id, url):
    return client.post("/api/config/public-base-url", json={"user_id": user_id, "url": url})


def test_only_a_lecturer_can_change_the_address(client):
    login_student(client, "300000501")
    assert _set(client, "300000501", "http://10.0.0.7:8000").status_code == 403
    assert _set(client, "nobody-here", "http://10.0.0.7:8000").status_code == 401


def test_invalid_address_is_400_with_a_clear_message(client):
    res = _set(client, DEFAULT_LECTURER_ID, "192.168.1.42:8000/dashboard")
    assert res.status_code == 400 and "http://" in res.json()["detail"]


def test_choice_is_persisted_and_survives_a_restart(client, session_factory, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "http://192.168.1.42:8000")
    res = _set(client, DEFAULT_LECTURER_ID, "http://10.0.0.7:8000/")
    assert res.status_code == 200 and res.json()["public_base_url"] == "http://10.0.0.7:8000"
    from app.models import AppSetting

    db = session_factory()
    try:
        assert db.get(AppSetting, "public_base_url").value == "http://10.0.0.7:8000"  # stored in the DB
    finally:
        db.close()
    assert client.get("/api/config").json()["public_base_url"] == "http://10.0.0.7:8000"


def test_new_start_ps1_address_replaces_a_stale_choice(client, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "http://192.168.1.42:8000")
    _set(client, DEFAULT_LECTURER_ID, "http://10.0.0.7:8000")
    # Network change: start.ps1 detected a phone hotspot and wrote a new PUBLIC_BASE_URL.
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "http://172.20.10.3:8000")
    assert client.get("/api/config").json()["public_base_url"] == "http://172.20.10.3:8000"


def test_empty_address_returns_to_the_env_value(client, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "http://192.168.1.42:8000")
    _set(client, DEFAULT_LECTURER_ID, "http://10.0.0.7:8000")
    res = _set(client, DEFAULT_LECTURER_ID, "")
    assert res.status_code == 200 and res.json()["public_base_url"] == "http://192.168.1.42:8000"


def test_health_allows_cross_origin_test_requests(client):
    res = client.get("/api/health", headers={"Origin": "http://localhost:8000"})
    assert res.headers.get("access-control-allow-origin") in {"*", "http://localhost:8000"}
