"""Render the promo's graphic layers with HTML + Playwright (app fonts and coffee palette).

Outputs to promo/.work/overlays/:
  under-<scene>.png    background, window shadow, phone body and caption for a scene
  mask-<layout>.png    rounded-corner alpha masks for the app window and the phone screen
  title.webm/end.webm  animated title and end cards (+ *.json with the clip start offset)

    python promo/scripts/overlays.py
"""

from __future__ import annotations

import json
import time

from playwright.sync_api import sync_playwright

from common import CARAMEL, COFFEE, CREAM, HEIGHT, MOCHA, OVERLAY_DIR, REPO_DIR, REPO_URL, WIDTH

# Geometry shared with edit.py.
LAYOUTS = {
    "full": {"window": (142, 26, 1636, 920)},
    "split": {"window": (70, 110, 1300, 731), "phone": (1478, 108, 390, 844)},
}
WINDOW_RADIUS = 22
PHONE_RADIUS = 46
PHONE_BEZEL = 13
STATUS_BAR = 46  # drawn above the recorded screen, so nothing covers the app

SCENES = {
    "attendance": ("full", "01", "Attendance", "Count the class from one photo, then export the attendance sheet"),
    "checkin": ("split", "02", "QR check-in", "Students scan the QR and check in from their phone"),
    "poll": ("full", "03", "Live poll", "Ask the room. Votes land on the chart in real time"),
    "quiz": ("split", "04", "Live quiz", "A timed quiz on every phone, with a live answer chart for you"),
    "summary": ("full", "05", "Lecture summary", "Drop in a transcript; the summary is posted to the course forum"),
    "homework": ("full", "06", "Homework review", "Score every submission and compare it with the whole cohort"),
    "forum": ("split", "07", "Course forum", "Questions and replies appear live on every screen"),
}

FONTS = (
    '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900'
    '&family=JetBrains+Mono:wght@500;600&display=swap" rel="stylesheet">'
)
BASE_CSS = f"""
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: {WIDTH}px; height: {HEIGHT}px; overflow: hidden; }}
body {{ font-family: 'Inter', system-ui, sans-serif; color: {COFFEE}; }}
.abs {{ position: absolute; }}
"""
MARK_SVG = (REPO_DIR / "static" / "img" / "loomed-mark.svg").read_text(encoding="utf-8")
BACKDROP = f"""
  background:
    radial-gradient(1200px 700px at 12% 0%, rgba(192,133,82,.16), transparent 60%),
    radial-gradient(900px 600px at 100% 100%, rgba(140,90,60,.14), transparent 60%),
    {CREAM};
"""
# Faint woven texture echoing the logo.
WEAVE = f"""
  background-image:
    repeating-linear-gradient(0deg, rgba(140,90,60,.05) 0 2px, transparent 2px 28px),
    repeating-linear-gradient(90deg, rgba(140,90,60,.05) 0 2px, transparent 2px 28px);
"""


def _page_html(body: str, css: str = "", transparent: bool = False) -> str:
    bg = "background: transparent;" if transparent else BACKDROP
    return f"""<!doctype html><html><head><meta charset="utf-8">{FONTS}
<style>{BASE_CSS} body {{ {bg} }} .weave {{ position:absolute; inset:0; {WEAVE} }} {css}</style></head>
<body>{body}</body></html>"""


def under_html(scene: str) -> str:
    layout, num, label, line = SCENES[scene]
    geo = LAYOUTS[layout]
    x, y, w, h = geo["window"]
    parts = [f'<div class="weave"></div>',
             f'<div class="abs" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;border-radius:{WINDOW_RADIUS}px;'
             f'background:#fff;box-shadow:0 30px 70px rgba(75,46,43,.22),0 0 0 1px rgba(140,90,60,.18)"></div>']
    if "phone" in geo:
        px, py, pw, ph = geo["phone"]
        b, sb = PHONE_BEZEL, STATUS_BAR
        parts.append(
            f'<div class="abs" style="left:{px - b}px;top:{py - sb - b}px;width:{pw + 2*b}px;height:{ph + sb + 2*b}px;'
            f'border-radius:{PHONE_RADIUS + b}px;background:{COFFEE};'
            f'box-shadow:0 30px 70px rgba(75,46,43,.30), inset 0 0 0 2px rgba(255,248,240,.12)"></div>')
        # Status bar: time, dynamic island, signal and battery.
        parts.append(f"""
          <div class="abs" style="left:{px}px;top:{py - sb}px;width:{pw}px;height:{sb + 2}px;background:{CREAM};
               border-radius:{PHONE_RADIUS}px {PHONE_RADIUS}px 0 0;display:flex;align-items:center;
               justify-content:space-between;padding:6px 30px 0 36px;font-weight:700;font-size:16px;color:#1f1412">
            <span>9:41</span>
            <span style="position:absolute;left:{pw/2 - 56}px;top:10px;width:112px;height:30px;border-radius:999px;
                  background:#140c0b"></span>
            <span style="display:flex;gap:6px;align-items:center">
              <svg width="18" height="12" viewBox="0 0 18 12"><g fill="#1f1412"><rect x="0" y="8" width="3" height="4" rx="1"/>
                <rect x="5" y="5" width="3" height="7" rx="1"/><rect x="10" y="2" width="3" height="10" rx="1"/>
                <rect x="15" y="0" width="3" height="12" rx="1"/></g></svg>
              <svg width="26" height="13" viewBox="0 0 26 13"><rect x="0.5" y="0.5" width="22" height="12" rx="3.5"
                fill="none" stroke="#1f1412" opacity=".45"/><rect x="2.5" y="2.5" width="16" height="8" rx="2" fill="#1f1412"/>
                <rect x="24" y="4" width="2" height="5" rx="1" fill="#1f1412" opacity=".45"/></svg>
            </span>
          </div>""")
        # Side buttons.
        parts.append(f'<div class="abs" style="left:{px + pw + b - 1}px;top:{py + 170}px;width:5px;height:90px;'
                     f'border-radius:3px;background:{COFFEE}"></div>')
        parts.append(f'<div class="abs" style="left:{px - b - 4}px;top:{py + 140}px;width:5px;height:56px;'
                     f'border-radius:3px;background:{COFFEE}"></div>')
        label_phone = (f'<div class="abs" style="left:{px - b}px;top:{py + ph + b + 14}px;width:{pw + 2*b}px;'
                       f'text-align:center;font-size:17px;font-weight:600;color:{MOCHA}">Student · phone</div>')
        label_desk = (f'<div class="abs" style="left:{x}px;top:{y - 40}px;font-size:17px;font-weight:600;'
                      f'color:{MOCHA}">Lecturer · laptop</div>')
        parts += [label_phone, label_desk]
    cap_top = y + h + (30 if layout == "full" else 44)
    parts.append(f"""
      <div class="abs" style="left:{x}px;width:{w}px;top:{cap_top}px;display:flex;justify-content:center">
        <div style="display:flex;align-items:center;gap:18px;background:{COFFEE};color:{CREAM};
             padding:14px 30px 14px 16px;border-radius:999px;box-shadow:0 14px 34px rgba(75,46,43,.25)">
          <span style="font-family:'JetBrains Mono';font-weight:600;font-size:18px;background:{CARAMEL};
                color:#fff;border-radius:999px;padding:6px 13px">{num}</span>
          <span style="font-weight:800;font-size:25px;letter-spacing:-.01em">{label}</span>
          <span style="width:2px;height:26px;background:rgba(255,248,240,.3)"></span>
          <span style="font-weight:500;font-size:24px;color:#f3e2cf">{line}</span>
        </div>
      </div>""")
    return _page_html("".join(parts))


def mask_html(w: int, h: int, radius: int, top_radius: int | None = None) -> str:
    tr = radius if top_radius is None else top_radius
    return _page_html(f'<div class="abs" style="left:0;top:0;width:{w}px;height:{h}px;'
                      f'border-radius:{tr}px {tr}px {radius}px {radius}px;background:#fff"></div>',
                      css=f"html,body{{width:{w}px;height:{h}px;background:#000}}")


CARD_CSS = f"""
@keyframes rise {{ from {{ opacity:0; transform: translateY(26px) }} to {{ opacity:1; transform:none }} }}
@keyframes pop {{ 0% {{ opacity:0; transform: scale(.6) rotate(-8deg) }} 70% {{ transform: scale(1.06) }}
                  100% {{ opacity:1; transform:none }} }}
@keyframes grow {{ from {{ transform: scaleX(0) }} to {{ transform: scaleX(1) }} }}
.stage {{ position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; }}
.mark {{ width:150px; height:150px; border-radius:38px; box-shadow:0 24px 60px rgba(140,90,60,.35);
         overflow:hidden; opacity:0; animation: pop .8s cubic-bezier(.2,.9,.3,1.2) .25s forwards }}
.mark svg {{ width:100%; height:100%; display:block }}
.word {{ margin-top:34px; font-size:132px; font-weight:900; letter-spacing:-.045em; color:{COFFEE};
         line-height:1; opacity:0; animation: rise .7s ease-out .65s forwards }}
.rule {{ margin-top:30px; width:120px; height:6px; border-radius:6px; background:{CARAMEL};
         transform-origin:center; transform:scaleX(0); animation: grow .6s ease-out 1.05s forwards }}
.tag {{ margin-top:30px; font-size:46px; font-weight:600; color:{MOCHA}; letter-spacing:-.01em;
        opacity:0; animation: rise .7s ease-out 1.25s forwards }}
.url {{ margin-top:46px; font-family:'JetBrains Mono'; font-size:30px; font-weight:600; color:{COFFEE};
        background:#fff; border:2px solid rgba(140,90,60,.25); padding:14px 26px; border-radius:18px;
        opacity:0; animation: rise .7s ease-out 1.6s forwards }}
"""


def card_html(kind: str) -> str:
    if kind == "title":
        inner = (f'<div class="mark">{MARK_SVG}</div><div class="word">Loomed</div><div class="rule"></div>'
                 f'<div class="tag">Simpler, LLM-ready teaching tools.</div>')
    else:
        url = REPO_URL.replace("https://", "")
        inner = (f'<div class="mark">{MARK_SVG}</div><div class="word">Loomed</div><div class="rule"></div>'
                 f'<div class="tag">Attendance, quizzes, polls and AI, woven into one class.</div>'
                 f'<div class="url">{url}</div>')
    return _page_html(f'<div class="weave"></div><div class="stage">{inner}</div>', css=CARD_CSS)


def render() -> None:
    OVERLAY_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()

        def shot(html: str, out: str, w: int = WIDTH, h: int = HEIGHT, transparent: bool = False) -> None:
            page = browser.new_page(viewport={"width": w, "height": h})
            page.set_content(html, wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            page.screenshot(path=str(OVERLAY_DIR / out), omit_background=transparent)
            page.close()

        for scene in SCENES:
            shot(under_html(scene), f"under-{scene}.png")
        for layout, geo in LAYOUTS.items():
            _, _, w, h = geo["window"]
            shot(mask_html(w, h, WINDOW_RADIUS), f"mask-{layout}.png", w, h)
        _, _, pw, ph = LAYOUTS["split"]["phone"]
        shot(mask_html(pw, ph, PHONE_RADIUS, top_radius=0), "mask-phone.png", pw, ph)

        # Animated cards: record the page and note when the animation starts.
        for kind, hold in (("title", 3.6), ("end", 4.6)):
            ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT},
                                      record_video_dir=str(OVERLAY_DIR / "raw"),
                                      record_video_size={"width": WIDTH, "height": HEIGHT})
            page = ctx.new_page()
            t0 = time.monotonic()
            # Load fonts first with the animation paused, then start it.
            page.set_content(card_html(kind).replace("<body>", "<body style='animation-play-state:paused'>"),
                             wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            page.add_style_tag(content="*{animation-play-state:paused !important}")
            page.wait_for_timeout(300)
            start = time.monotonic() - t0
            page.evaluate("document.querySelectorAll('style').forEach(s => { if (s.textContent.includes('paused !important')) s.remove(); })")
            page.wait_for_timeout(int((hold + 0.6) * 1000))
            video = page.video
            ctx.close()
            dst = OVERLAY_DIR / f"{kind}.webm"
            dst.unlink(missing_ok=True)
            video_path = video.path()
            __import__("pathlib").Path(video_path).replace(dst)
            (OVERLAY_DIR / f"{kind}.json").write_text(json.dumps({"start": round(start, 3), "duration": hold}))
        browser.close()
    print(f"Overlays in {OVERLAY_DIR}")


if __name__ == "__main__":
    render()
