"""The address phones use for QR codes (PUBLIC_BASE_URL), LAN candidates and the QR URL builder.

Inside Docker the server only sees the container's IP, so the Windows host detects its LAN
addresses (start.ps1) and passes them in as PUBLIC_BASE_URL and HOST_LAN_IPS.

A lecturer can pick another address in the dashboard; that choice is stored in the
`app_settings` table and survives restarts. It applies only while PUBLIC_BASE_URL is the value it
was chosen against: when start.ps1 writes a new address after a network change (e.g. a phone
hotspot), the stale choice is ignored and the new address wins.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.config import settings
from app.models import AppSetting, utcnow

KEY_URL = "public_base_url"
KEY_URL_ENV = "public_base_url_env"  # the PUBLIC_BASE_URL in effect when the lecturer chose KEY_URL
_HOST_LABEL = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)$")


def normalize_public_base_url(raw: Optional[str]) -> str:
    """Validate http(s)://host[:port] and return it normalized; "" means "not set". Raises ValueError."""
    text = (raw or "").strip()
    if not text:
        return ""
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("The address must start with http:// or https://")
    if parts.username or parts.password:
        raise ValueError("The address must not contain a user name or password")
    if parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise ValueError("Use only http(s)://host[:port], without a path, query or #fragment")
    host = parts.hostname or ""
    if not host:
        raise ValueError("The address has no host name")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("The port must be a number from 1 to 65535") from exc
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("The port must be a number from 1 to 65535")
    try:
        ip = ipaddress.ip_address(host)
        shown = f"[{ip.compressed}]" if ip.version == 6 else ip.compressed
    except ValueError:
        labels = host.rstrip(".").split(".")
        if len(host) > 253 or not all(_HOST_LABEL.match(label) for label in labels):
            raise ValueError(f"'{host}' is not a valid host name or IP address") from None
        shown = host.rstrip(".").lower()
    return f"{scheme}://{shown}" + (f":{port}" if port is not None else "")


def build_qr_url(base: str, qr_path: str) -> str:
    """Join the phone address and a QR path ("/s/<token>", "/checkin/<token>") with exactly one slash."""
    return f"{(base or '').rstrip('/')}/{(qr_path or '').lstrip('/')}"


def lan_candidates() -> list[str]:
    """LAN addresses detected on the host (HOST_LAN_IPS), as http://<ip>:<port>, valid IPv4 only."""
    out: list[str] = []
    for item in re.split(r"[,\s;]+", settings.HOST_LAN_IPS or ""):
        try:
            ip = ipaddress.IPv4Address(item.strip())
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            continue
        url = f"http://{ip}:{settings.HOST_LAN_PORT}"
        if url not in out:
            out.append(url)
    return out


def _env_url() -> str:
    try:
        return normalize_public_base_url(settings.PUBLIC_BASE_URL)
    except ValueError:
        return ""


def get_public_base_url(db: Session) -> str:
    """The lecturer's saved address while PUBLIC_BASE_URL is unchanged; otherwise PUBLIC_BASE_URL."""
    saved = db.get(AppSetting, KEY_URL)
    chosen_against = db.get(AppSetting, KEY_URL_ENV)
    env = _env_url()
    if saved is not None and (chosen_against.value if chosen_against else "") == env:
        return saved.value
    return env


def set_public_base_url(db: Session, raw: str) -> str:
    """Validate and persist the lecturer's choice ("" clears it). Returns the address now in effect."""
    value = normalize_public_base_url(raw)
    if not value:
        for key in (KEY_URL, KEY_URL_ENV):
            row = db.get(AppSetting, key)
            if row is not None:
                db.delete(row)
    else:
        for key, val in ((KEY_URL, value), (KEY_URL_ENV, _env_url())):
            row = db.get(AppSetting, key)
            if row is None:
                db.add(AppSetting(key=key, value=val, updated_at=utcnow()))
            else:
                row.value, row.updated_at = val, utcnow()
    db.commit()
    return get_public_base_url(db)


def candidates(db: Session) -> list[str]:
    """Every address worth offering in the dashboard, most likely first."""
    out = []
    for url in [get_public_base_url(db), _env_url(), *lan_candidates()]:
        if url and url not in out:
            out.append(url)
    return out
