"""Server-side upload validation for every upload endpoint.

Each upload is checked, in this order, before anything is saved, processed or posted:
  1. extension allowlist (the same lists the UI uses), else 415;
  2. size limit, enforced while reading (never reads more than the limit + 1 byte), else 400;
  3. content check, else 400:
       images        Pillow (verify), or OpenCV when Pillow is missing
       audio/video   file signature, plus ffprobe (must have an audio / video stream) when installed
       .xlsx         a readable workbook (openpyxl)
       text-like     no binary content; .vtt / .srt must contain cue timings ("-->")
The stored file name is reduced to its base name, so "../" in a client file name cannot escape uploads/.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, UploadFile, status

from app.config import settings

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".avi")
AUDIO_EXTENSIONS = (".m4a", ".mp3", ".wav")
TEXT_EXTENSIONS = (".txt", ".md", ".csv", ".vtt", ".srt")

# Allowlists per endpoint, identical to the UI's validateUploadFile() lists in static/js/lecturer.js.
LECTURE_UPLOAD = (".mp4", ".m4a", ".mp3", ".wav", ".vtt", ".srt", ".txt", ".md")
PHOTO_UPLOAD = IMAGE_EXTENSIONS
FRAME_UPLOAD = IMAGE_EXTENSIONS + VIDEO_EXTENSIONS
QUIZ_UPLOAD = (".xlsx",)
ROSTER_UPLOAD = (".csv", ".xlsx")

INVALID_IMAGE = "Invalid or unreadable image"
CHUNK = 1024 * 1024


@dataclass(frozen=True)
class ValidatedUpload:
    filename: str  # base name only
    suffix: str
    data: bytes


def _limit_bytes(suffix: str) -> int:
    if suffix in IMAGE_EXTENSIONS:
        mb = settings.MAX_IMAGE_UPLOAD_MB
    elif suffix in VIDEO_EXTENSIONS or suffix in AUDIO_EXTENSIONS:
        mb = settings.MAX_MEDIA_UPLOAD_MB
    else:
        mb = settings.MAX_DOCUMENT_UPLOAD_MB
    return int(mb * 1024 * 1024)


def safe_name(raw: Optional[str], default: str) -> str:
    name = re.split(r"[\\/]", (raw or "").strip())[-1].strip() or default
    return name if name not in {".", ".."} else default


def _bad(message: str, code: int = status.HTTP_400_BAD_REQUEST) -> HTTPException:
    return HTTPException(status_code=code, detail=message)


# ---------------------------------------------------------------- content checks
def check_image(data: bytes) -> None:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            img.verify()
        return
    except ImportError:
        pass
    except Exception as exc:
        raise _bad(INVALID_IMAGE) from exc
    try:
        import cv2
        import numpy as np
    except ImportError as exc:  # pragma: no cover - Pillow is in requirements.txt
        raise _bad("Image validation is unavailable on this server (install Pillow).",
                   status.HTTP_503_SERVICE_UNAVAILABLE) from exc
    if cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR) is None:
        raise _bad(INVALID_IMAGE)


def _signature_ok(data: bytes, suffix: str) -> bool:
    head = data[:16]
    if suffix in {".mp4", ".m4a", ".mov"}:
        return head[4:8] in {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}
    if suffix == ".mp3":
        return head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    if suffix == ".wav":
        return head.startswith(b"RIFF") and head[8:12] == b"WAVE"
    if suffix == ".avi":
        return head.startswith(b"RIFF") and head[8:12] == b"AVI "
    return False


def probe_streams(data: bytes, suffix: str) -> Optional[set[str]]:
    """Stream types ffprobe finds ({"audio", "video"}), or None when ffprobe is not installed."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        path = Path(tmp.name)
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=60,
        )
        return {line.strip() for line in proc.stdout.splitlines() if line.strip()} if proc.returncode == 0 else set()
    except Exception:
        return set()
    finally:
        path.unlink(missing_ok=True)


def check_media(data: bytes, suffix: str, need: str) -> None:
    kind = "video" if need == "video" else "audio/video"
    if not _signature_ok(data, suffix):
        raise _bad(f"Invalid or unreadable {kind} file: the content is not a real {suffix} file.")
    streams = probe_streams(data, suffix)
    if streams is not None and need not in streams:
        raise _bad(f"Invalid or unreadable {kind} file: no {need} track found.")


def check_xlsx(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise _bad("Invalid or unreadable Excel file: the content is not an .xlsx workbook.")
    try:
        from openpyxl import load_workbook

        load_workbook(io.BytesIO(data), read_only=True).close()
    except Exception as exc:
        raise _bad("Invalid or unreadable Excel file.") from exc


def check_text(data: bytes, suffix: str) -> None:
    head = data[:8192]
    utf16 = head.startswith((b"\xff\xfe", b"\xfe\xff"))
    if not utf16 and (b"\x00" in head or head.startswith(b"MZ")):
        raise _bad(f"Invalid {suffix} file: it contains binary data, not text.")
    if suffix in {".vtt", ".srt"}:
        text = data.decode("utf-16" if utf16 else "utf-8", errors="ignore")
        if "-->" not in text:
            raise _bad(f"Invalid {suffix} subtitle file: no cue timings (\"-->\") found.")


# ---------------------------------------------------------------- entry point
async def read_validated(upload: UploadFile, allowed: tuple[str, ...], label: str,
                         media_needs: str = "audio") -> ValidatedUpload:
    """Read and validate an upload; raises HTTPException 415/400 with a clear message."""
    name = safe_name(upload.filename, "upload")
    suffix = Path(name).suffix.lower()
    if suffix not in allowed:
        raise _bad(f"Unsupported file type '{suffix or name}' for {label}. Allowed: {', '.join(allowed)}.",
                   status.HTTP_415_UNSUPPORTED_MEDIA_TYPE)

    limit = _limit_bytes(suffix)
    buf = bytearray()
    while True:
        chunk = await upload.read(CHUNK)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > limit:
            raise _bad(f"The {label} is too large. The maximum for {suffix} files is {limit / 1024 / 1024:g} MB.")
    data = bytes(buf)
    if not data:
        raise _bad(f"The {label} is empty (0 bytes).")

    if suffix in IMAGE_EXTENSIONS:
        check_image(data)
    elif suffix in VIDEO_EXTENSIONS:
        check_media(data, suffix, media_needs)  # attendance videos need video, lecture recordings audio
    elif suffix in AUDIO_EXTENSIONS:
        check_media(data, suffix, "audio")
    elif suffix == ".xlsx":
        check_xlsx(data)
    elif suffix in TEXT_EXTENSIONS:
        check_text(data, suffix)
    return ValidatedUpload(filename=name, suffix=suffix, data=data)
