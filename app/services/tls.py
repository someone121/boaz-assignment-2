"""TLS trust for outbound calls (AI provider, git clone, pip).

An extra CA (for example a corporate TLS-inspecting proxy) is ADDED to the normal
certifi roots; nothing here ever turns certificate verification off.

The extra CA is the first of these that exists:
  1. SSL_CERT_FILE      (in Docker this is the system bundle, which already includes it)
  2. REQUESTS_CA_BUNDLE
  3. certs/extra-ca.crt in the project root

`python -m app.services.tls` prints the path of a combined bundle (certifi + extra CA),
so pip can use it locally:  PIP_CERT="$(python -m app.services.tls)" pip install ...
"""

from __future__ import annotations

import hashlib
import os
import ssl
import tempfile
from pathlib import Path
from typing import Optional

from app.config import BASE_DIR

PROJECT_EXTRA_CA = BASE_DIR / "certs" / "extra-ca.crt"


def extra_ca_file() -> Optional[Path]:
    for name in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        value = os.environ.get(name, "").strip()
        if value and Path(value).is_file():
            return Path(value)
    return PROJECT_EXTRA_CA if PROJECT_EXTRA_CA.is_file() else None


def ssl_context() -> ssl.SSLContext:
    """certifi roots plus the extra CA (if any). Verification and hostname checks stay on."""
    import certifi

    ctx = ssl.create_default_context(cafile=certifi.where())
    extra = extra_ca_file()
    if extra is not None:
        ctx.load_verify_locations(cafile=str(extra))
    return ctx


def combined_ca_bundle() -> Optional[Path]:
    """A PEM file with certifi roots + the extra CA, for tools that take one CA file (git, pip)."""
    extra = extra_ca_file()
    if extra is None:
        return None
    import certifi

    pem = Path(certifi.where()).read_bytes().rstrip(b"\n") + b"\n" + extra.read_bytes()
    digest = hashlib.sha256(pem).hexdigest()[:16]
    target = Path(tempfile.gettempdir()) / f"loomed-ca-bundle-{digest}.pem"
    if not target.exists():
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(pem)
        tmp.replace(target)
    return target


def git_env(base: dict[str, str]) -> dict[str, str]:
    """Environment for `git clone` that trusts the combined bundle (OpenSSL backend)."""
    env = dict(base)
    bundle = combined_ca_bundle()
    if bundle is not None:
        env["GIT_SSL_CAINFO"] = str(bundle)
    return env


if __name__ == "__main__":
    path = combined_ca_bundle()
    print(path if path else "")
