"""Render an original illustrated class photo (no real people) for the attendance scene.

Students are drawn as simple shaded figures seated in rows, then the page is screenshotted
to assets/class-photo.jpg. YOLO detects them as people, so the app draws real bounding boxes.

    python promo/scripts/class_photo.py
"""

from __future__ import annotations

import random

from playwright.sync_api import sync_playwright

from common import ASSETS_DIR

SKIN = ["#f1c9a5", "#e0ac83", "#c68c5f", "#8d5a3b", "#6b4329", "#f6d7bd"]
HAIR = ["#2b1d16", "#4a2f1f", "#1b1b1b", "#7a4b2a", "#b5835a", "#3a2a22"]
SHIRT = ["#3d6b8c", "#a34d3c", "#5b7f4d", "#7d5a8c", "#c9a24a", "#2f4f5f", "#9c6b4a", "#566573"]


def person_svg(x: float, y: float, s: float, rnd: random.Random) -> str:
    skin, hair, shirt = rnd.choice(SKIN), rnd.choice(HAIR), rnd.choice(SHIRT)
    long_hair = rnd.random() < 0.45
    tilt = rnd.uniform(-6, 6)
    hair_back = (
        f'<path d="M{-27*s} {-118*s} Q0 {-160*s} {27*s} {-118*s} L{30*s} {-70*s} Q0 {-60*s} {-30*s} {-70*s} Z" fill="{hair}"/>'
        if long_hair else ""
    )
    return f"""
    <g transform="translate({x},{y}) rotate({tilt})">
      {hair_back}
      <path d="M{-62*s} 0 Q{-60*s} {-70*s} {-30*s} {-82*s} L{30*s} {-82*s} Q{60*s} {-70*s} {62*s} 0 Z" fill="{shirt}"/>
      <path d="M{-62*s} 0 Q{-60*s} {-70*s} {-30*s} {-82*s} L{-18*s} {-82*s} Q{-40*s} {-50*s} {-36*s} 0 Z" fill="#000" opacity="0.12"/>
      <rect x="{-10*s}" y="{-96*s}" width="{20*s}" height="{18*s}" fill="{skin}"/>
      <ellipse cx="0" cy="{-120*s}" rx="{24*s}" ry="{29*s}" fill="{skin}"/>
      <ellipse cx="{-24*s}" cy="{-118*s}" rx="{4*s}" ry="{7*s}" fill="{skin}"/>
      <ellipse cx="{24*s}" cy="{-118*s}" rx="{4*s}" ry="{7*s}" fill="{skin}"/>
      <path d="M{-25*s} {-122*s} Q{-26*s} {-156*s} 0 {-152*s} Q{26*s} {-156*s} {25*s} {-122*s} Q{12*s} {-138*s} {-25*s} {-122*s} Z" fill="{hair}"/>
      <circle cx="{-9*s}" cy="{-119*s}" r="{2.6*s}" fill="#2b1d16"/>
      <circle cx="{9*s}" cy="{-119*s}" r="{2.6*s}" fill="#2b1d16"/>
      <path d="M{-7*s} {-106*s} Q0 {-101*s} {7*s} {-106*s}" stroke="#7a3e2b" stroke-width="{2*s}" fill="none" stroke-linecap="round"/>
      <path d="M{-58*s} {-10*s} Q{-30*s} {8*s} 0 {4*s} Q{30*s} {8*s} {58*s} {-10*s}" stroke="{skin}" stroke-width="{13*s}" fill="none" stroke-linecap="round"/>
    </g>"""


def build_svg(width: int = 1600, height: int = 1000) -> str:
    rnd = random.Random(7)
    rows = [  # (y baseline, scale, x positions)
        (430, 0.78, [250, 430, 610, 790, 970, 1150, 1330]),
        (650, 0.98, [180, 400, 620, 840, 1060, 1280, 1480]),
        (900, 1.22, [300, 580, 860, 1140, 1400]),
    ]
    people, desks = [], []
    for y, s, xs in rows:
        for x in xs:
            people.append(person_svg(x + rnd.uniform(-18, 18), y, s, rnd))
        desks.append(
            f'<rect x="60" y="{y - 6*s}" width="{width - 120}" height="{46*s}" rx="{8*s}" fill="#a0724c"/>'
            f'<rect x="60" y="{y - 6*s}" width="{width - 120}" height="{9*s}" rx="{4*s}" fill="#c4956a"/>'
        )
    # Paint row by row (back to front) so nearer desks overlap farther students.
    body = ""
    idx = 0
    for r, (_, _, xs) in enumerate(rows):
        body += "".join(people[idx: idx + len(xs)]) + desks[r]
        idx += len(xs)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
      <defs>
        <linearGradient id="wall" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#efe3d3"/><stop offset="1" stop-color="#d9c6ae"/>
        </linearGradient>
        <linearGradient id="floor" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#b08560"/><stop offset="1" stop-color="#8a6243"/>
        </linearGradient>
      </defs>
      <rect width="{width}" height="{height}" fill="url(#wall)"/>
      <rect y="560" width="{width}" height="{height - 560}" fill="url(#floor)"/>
      <rect x="420" y="70" width="760" height="230" rx="10" fill="#34463d" stroke="#8c5a3c" stroke-width="14"/>
      <text x="460" y="150" font-family="Segoe Print, Comic Sans MS, cursive" font-size="44" fill="#e8efe9" opacity="0.85">Strategy Pattern</text>
      <text x="460" y="215" font-family="Segoe Print, Comic Sans MS, cursive" font-size="30" fill="#e8efe9" opacity="0.7">Context → Strategy.execute()</text>
      <rect x="90" y="90" width="230" height="300" rx="8" fill="#cfe3ee" stroke="#f6efe6" stroke-width="12"/>
      <rect x="1290" y="90" width="230" height="300" rx="8" fill="#cfe3ee" stroke="#f6efe6" stroke-width="12"/>
      {body}
    </svg>"""


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    out = ASSETS_DIR / "class-photo.jpg"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.set_content(f"<html><body style='margin:0'>{build_svg()}</body></html>")
        page.screenshot(path=str(out), type="jpeg", quality=92)
        browser.close()
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
