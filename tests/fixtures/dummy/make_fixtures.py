"""Regenerate the binary TEST DATA fixtures (all invented).

    python tests/fixtures/dummy/make_fixtures.py

Makes:
  course/lecture-01-slides.pdf, course/lecture-02-slides.pdf   5 slides each (Chromium print to PDF)
  photos/class-photo-test.jpg   the promo's invented illustration with a "TEST DATA" band
  photos/empty-room.jpg         a drawn classroom with nobody in it
  photos/blurry-class.jpg       the class photo, heavily blurred
  audio/lecture-test.mp3        ~70 s, Windows text-to-speech reading audio/expected-transcript.txt
  quiz/quiz-5-questions.xlsx    5 questions in Loomed's import format

Needs Playwright Chromium (pip install -r promo/requirements.txt). The audio needs Windows
(System.Speech) and ffmpeg; on other systems that step is skipped and the existing file is kept.
"""

from __future__ import annotations

import base64
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CLASS_PHOTO_SOURCE = REPO / "promo" / "scripts" / "assets" / "class-photo.jpg"  # read only

STYLE = """
<style>
  body { margin: 0; font-family: Segoe UI, Arial, sans-serif; color: #4b2e2b; }
  .slide { width: 1280px; height: 720px; box-sizing: border-box; padding: 64px 80px; background: #fff8f0;
           page-break-after: always; position: relative; }
  .slide h1 { font-size: 52px; margin: 0 0 24px; } .slide h2 { font-size: 40px; margin: 0 0 24px; }
  .slide li { font-size: 28px; margin: 10px 0; } .slide p { font-size: 26px; }
  .badge { position: absolute; right: 40px; bottom: 28px; font-size: 18px; font-weight: 700;
           color: #b91c1c; letter-spacing: 2px; }
  pre { font-size: 22px; background: #f3e4d4; padding: 16px; border-radius: 12px; }
</style>
"""

DECKS = {
    "lecture-01-slides.pdf": [
        ("h1", "Session 1: Classes, Interfaces and SOLID", "<p>Software Design 101 (TEST DATA course)</p>"),
        ("h2", "Why classes?", "<ul><li>Group data with behaviour</li><li>Hide details behind methods</li><li>Name ideas from the problem</li></ul>"),
        ("h2", "Interfaces", "<ul><li>A contract: what, not how</li><li>Callers depend on the contract</li><li>Swap implementations freely</li></ul>"),
        ("h2", "SOLID in one slide", "<ul><li>Single responsibility</li><li>Open / closed</li><li>Liskov substitution</li><li>Interface segregation</li><li>Dependency inversion</li></ul>"),
        ("h2", "Next session", "<p>The Strategy pattern, plus Homework 1.</p>"),
    ],
    "lecture-02-slides.pdf": [
        ("h1", "Session 2: The Strategy Pattern", "<p>Software Design 101 (TEST DATA course)</p>"),
        ("h2", "The problem", "<pre>if kind == 'student': ...\nelif kind == 'senior': ...\nelif kind == 'staff': ...</pre>"),
        ("h2", "The pattern", "<ul><li><code>DiscountStrategy.apply(amount)</code></li><li>One class per rule</li><li>Inject the strategy</li></ul>"),
        ("h2", "Strategy vs State", "<ul><li>State: the object changes its own behaviour</li><li>Strategy: the client chooses it</li></ul>"),
        ("h2", "Homework 1", "<p>Refactor the price calculator and write boundary tests.</p>"),
    ],
}

EMPTY_ROOM_SVG = """
<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="853" viewBox="0 0 1280 853">
  <rect width="1280" height="853" fill="#efe4d6"/>
  <rect y="560" width="1280" height="293" fill="#c9a27e"/>
  <rect x="390" y="90" width="500" height="250" rx="10" fill="#2f4a3a" stroke="#6b4f3a" stroke-width="14"/>
  <text x="640" y="225" font-family="Segoe UI, Arial" font-size="40" fill="#e8efe8" text-anchor="middle">Session 3: Testing</text>
  <rect x="80" y="120" width="210" height="300" fill="#bcd6e6" stroke="#fff" stroke-width="10"/>
  <rect x="990" y="120" width="210" height="300" fill="#bcd6e6" stroke="#fff" stroke-width="10"/>
  {desks}
  <rect y="793" width="1280" height="60" fill="#7f1d1d"/>
  <text x="640" y="834" font-family="Segoe UI, Arial" font-size="30" font-weight="700" fill="#fff" text-anchor="middle"
        letter-spacing="4">TEST DATA: EMPTY ROOM (invented drawing, nobody present)</text>
</svg>
"""


def _desks() -> str:
    rows = []
    for r, (y, w, h) in enumerate([(470, 150, 46), (560, 170, 52), (660, 190, 58)]):
        for c in range(5):
            x = 120 + c * 220 - r * 10
            rows.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#8b5e3c"/>')
            rows.append(f'<rect x="{x + 30}" y="{y + h}" width="12" height="40" fill="#5b3b25"/>')
            rows.append(f'<rect x="{x + w - 42}" y="{y + h}" width="12" height="40" fill="#5b3b25"/>')
    return "\n".join(rows)


def make_pdfs(page) -> None:
    out = HERE / "course"
    for name, slides in DECKS.items():
        html = STYLE + "".join(
            f'<div class="slide"><{tag}>{title}</{tag}>{body}<div class="badge">TEST DATA</div></div>'
            for tag, title, body in slides
        )
        page.set_content(html)
        page.pdf(path=str(out / name), width="1280px", height="720px", print_background=True)
        print("wrote", out / name)


def make_photos(page) -> None:
    out = HERE / "photos"
    out.mkdir(exist_ok=True)
    src = base64.b64encode(CLASS_PHOTO_SOURCE.read_bytes()).decode()
    page.set_content(f'<img id="p" src="data:image/jpeg;base64,{src}" style="display:block">')
    w, h = page.evaluate("[p.naturalWidth, p.naturalHeight]")
    band = (f'<div style="position:absolute;left:0;right:0;bottom:0;height:{max(28, h // 22)}px;background:#7f1d1d;'
            f'color:#fff;font:700 {max(16, h // 40)}px Segoe UI,Arial;display:flex;align-items:center;'
            f'justify-content:center;letter-spacing:3px">TEST DATA: invented class illustration</div>')
    for name, filt in [("class-photo-test.jpg", "none"), ("blurry-class.jpg", "blur(9px)")]:
        page.set_viewport_size({"width": w, "height": h})
        page.set_content(
            f'<body style="margin:0;overflow:hidden"><div style="position:relative;width:{w}px;height:{h}px">'
            f'<img src="data:image/jpeg;base64,{src}" style="display:block;filter:{filt}">{band}</div></body>'
        )
        page.screenshot(path=str(out / name), type="jpeg", quality=88, clip={"x": 0, "y": 0, "width": w, "height": h})
        print("wrote", out / name, f"{w}x{h}")
    page.set_viewport_size({"width": 1280, "height": 853})
    page.set_content('<body style="margin:0">' + EMPTY_ROOM_SVG.format(desks=_desks()) + "</body>")
    page.screenshot(path=str(out / "empty-room.jpg"), type="jpeg", quality=88,
                    clip={"x": 0, "y": 0, "width": 1280, "height": 853})
    print("wrote", out / "empty-room.jpg")


def make_audio() -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        winget = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
        found = sorted(winget.glob("Gyan.FFmpeg*/*/bin/ffmpeg.exe")) if winget.exists() else []
        ffmpeg = str(found[-1]) if found else None
    if sys.platform != "win32" or not ffmpeg:
        print("skipped audio (needs Windows text-to-speech and ffmpeg)")
        return
    text = (HERE / "audio" / "expected-transcript.txt").read_text(encoding="utf-8").replace("\n", " ")
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "tts.wav"
        script = (
            "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.SetOutputToWaveFile('{wav}'); $s.Speak([IO.File]::ReadAllText('{Path(tmp) / 't.txt'}')); $s.Dispose()"
        )
        (Path(tmp) / "t.txt").write_text(text, encoding="utf-8")
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, timeout=300)
        out = HERE / "audio" / "lecture-test.mp3"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(wav), "-ac", "1", "-ar", "16000", "-b:a", "32k",
                        "-metadata", "title=TEST DATA lecture (synthetic speech)", str(out)], check=True, timeout=300)
        print("wrote", out)


def make_quiz() -> None:
    from openpyxl import Workbook

    out = HERE / "quiz"
    out.mkdir(exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "TEST DATA quiz"
    ws.append(["Question", "A", "B", "C", "D", "Correct"])
    ws.append(["[TEST] Which pattern swaps an algorithm at runtime?", "Strategy", "Singleton", "Adapter", "Facade", "A"])
    ws.append(["[TEST] What does the O in SOLID stand for?", "Object", "Open/closed", "Override", "Optional", "B"])
    ws.append(["[TEST] Where does the calculator get its strategy?", "A global", "Inheritance", "Constructor", "A file", "C"])
    ws.append(["[TEST] Strategy vs State: who picks the behaviour in Strategy?", "The object", "The database", "Nobody", "The client", "D"])
    ws.append(["[TEST] A boundary value for a discount is...", "0", "Blue", "None of these", "A class", "A"])
    wb.save(out / "quiz-5-questions.xlsx")
    print("wrote", out / "quiz-5-questions.xlsx")


def main() -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        make_pdfs(page)
        make_photos(page)
        browser.close()
    make_quiz()
    make_audio()


if __name__ == "__main__":
    main()
