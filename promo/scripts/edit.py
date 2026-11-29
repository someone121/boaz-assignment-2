"""Edit the recorded clips into promo/loomed-promo.mp4, promo/loomed-teaser.mp4 and the poster.

Scenes are cut from the timestamps record.py logged (so waits such as YOLO loading or
git clones are skipped), composited onto the layers from overlays.py, and joined with
short crossfades. Output: 1920x1080, H.264, 30 fps, no audio.

    python promo/scripts/edit.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from common import CLIPS_DIR, FPS, FRAMES_DIR, HEIGHT, OVERLAY_DIR, PROMO_DIR, WIDTH, WORK_DIR, find_ffmpeg
from overlays import LAYOUTS, SCENES as SCENE_LAYOUTS

FFMPEG = find_ffmpeg("ffmpeg")
FFPROBE = find_ffmpeg("ffprobe")
FADE = 0.5
TEASER_FADE = 0.4
TEASER_LENGTH = 15.0
SCENE_DIR = WORK_DIR / "scenes"

# Desktop region shown in the window (x, y, w, h), in recorded 1920x1080 pixels.
DASHBOARD_CROP = (160, 0, 1600, 900)
FORUM_CROP = (320, 0, 1280, 720)

# Each segment: (from_mark, delta, to_mark, delta, speed).
MAIN_CUT = {
    "attendance": [("start", 0.2, "counting", 0.5, 1.5), ("counted", -0.1, "counted", 3.0, 1.0),
                   ("export", -0.2, "end", -0.3, 1.0)],
    "checkin": [("start", 0.0, "scan", 0.0, 1.6), ("scan", 0.0, "checked_in", 0.0, 1.3),
                ("checked_in", 0.0, "checked_in", 3.0, 1.0)],
    "poll": [("start", 0.2, "broadcast", 0.1, 1.4), ("broadcast", 0.1, "all_votes", 0.3, 1.2),
             ("all_votes", 0.3, "all_votes", 1.3, 1.0)],
    "quiz": [("start", 0.0, "launched", 0.6, 1.6), ("launched", 0.6, "answered", 0.0, 1.4),
             ("answered", 0.0, "all_answers", 0.2, 1.5), ("all_answers", 0.2, "all_answers", 1.4, 1.0)],
    # The summary/review come from pregen.py; the scene shows ~2.5 s of "in progress" and then the result.
    "summary": [("start", 0.0, "summary_ready", 2.6, 1.3), ("forum_ready", -0.1, "end", -0.2, 1.0)],
    "homework": [("start", 0.0, "submitted", 0.0, 3.0), ("submitted", 0.0, "results", -0.2, 1.2),
                 ("results", -0.2, "end", -0.2, 1.0)],
    "forum": [("start", 0.0, "sent", 0.2, 1.5), ("sent", 0.2, "end", -0.2, 1.0)],
}
MAIN_ORDER = ["attendance", "checkin", "poll", "quiz", "summary", "homework", "forum"]

TEASER_CUT = {
    "attendance": [("counted", -0.1, "counted", 2.6, 1.0)],
    "poll": [("broadcast", 0.5, "broadcast", 3.0, 1.0)],
    "quiz": [("answered", -0.4, "all_answers", 0.6, 1.4)],
    "summary": [("submitted", -0.2, "summary_ready", 2.2, 1.0)],
}
TEASER_ORDER = ["attendance", "poll", "quiz", "summary"]

# The poll chart sits low on the page, so that scene shows the whole viewport.
CROPS = {"forum": FORUM_CROP, "poll": (0, 0, 1920, 1080)}


def run(args: list[str]) -> None:
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], check=True, timeout=600)


def probe_duration(path: Path) -> float:
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True, timeout=60).stdout
    return float(out.strip())


def x264(out: Path) -> list[str]:
    return ["-an", "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-movflags", "+faststart", str(out)]


def _segments_filter(src: str, prefix: str, segs: list[tuple[float, float, float]]) -> str:
    """Cut [src] into time segments (each with its own speed) and concat them into [<prefix>cat]."""
    n = len(segs)
    parts = [f"[{src}]split={n}" + "".join(f"[{prefix}s{i}]" for i in range(n))] if n > 1 else []
    names = []
    for i, (a, b, speed) in enumerate(segs):
        seg_in = f"{prefix}s{i}" if n > 1 else src
        parts.append(f"[{seg_in}]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{speed}[{prefix}t{i}]")
        names.append(f"[{prefix}t{i}]")
    parts.append("".join(names) + f"concat=n={n}:v=1:a=0,fps={FPS}[{prefix}cat]")
    return ";".join(parts)


def render_scene(name: str, cut: list[tuple], manifest: dict, out: Path) -> float:
    entry = manifest[name]
    marks = entry["marks"]
    layout = SCENE_LAYOUTS[name][0]
    geo = LAYOUTS[layout]
    scene_segs = [(marks[m1] + d1, marks[m2] + d2, speed) for m1, d1, m2, d2, speed in cut]
    duration = sum((b - a) / s for a, b, s in scene_segs)

    inputs = ["-loop", "1", "-t", f"{duration:.3f}", "-i", str(OVERLAY_DIR / f"under-{name}.png")]
    filters = []
    # Desktop window.
    desk = entry["clips"]["desktop"]
    inputs += ["-i", str(CLIPS_DIR / desk["file"]), "-loop", "1", "-i", str(OVERLAY_DIR / f"mask-{layout}.png")]
    segs = [(a - desk["offset"], b - desk["offset"], s) for a, b, s in scene_segs]
    filters.append(_segments_filter("1:v", "d", segs))
    cx, cy, cw, ch = CROPS.get(name, DASHBOARD_CROP)
    wx, wy, ww, wh = geo["window"]
    filters.append(f"[dcat]crop={cw}:{ch}:{cx}:{cy},scale={ww}:{wh}:flags=lanczos,format=rgba[dv]")
    filters.append(f"[2:v]format=gray,scale={ww}:{wh}[dm];[dv][dm]alphamerge[dwin]")
    filters.append(f"[0:v]format=rgba[bg];[bg][dwin]overlay={wx}:{wy}:shortest=1[c1]")
    last = "c1"
    if "phone" in entry["clips"]:
        ph = entry["clips"]["phone"]
        px, py, pw, phh = geo["phone"]
        inputs += ["-i", str(CLIPS_DIR / ph["file"]), "-loop", "1", "-i", str(OVERLAY_DIR / "mask-phone.png")]
        psegs = [(a - ph["offset"], b - ph["offset"], s) for a, b, s in scene_segs]
        filters.append(_segments_filter("3:v", "p", psegs))
        filters.append(f"[pcat]scale={pw}:{phh}:flags=lanczos,format=rgba[pv]")
        filters.append(f"[4:v]format=gray,scale={pw}:{phh}[pm];[pv][pm]alphamerge[pwin]")
        filters.append(f"[{last}][pwin]overlay={px}:{py}:shortest=1[c2]")
        last = "c2"
    filters.append(f"[{last}]format=yuv420p[out]")
    run([*inputs, "-filter_complex", ";".join(filters), "-map", "[out]", "-t", f"{duration:.3f}", *x264(out)])
    return duration


def render_card(kind: str, hold: float, out: Path) -> float:
    meta = json.loads((OVERLAY_DIR / f"{kind}.json").read_text())
    start = meta["start"]
    run(["-ss", f"{start:.3f}", "-i", str(OVERLAY_DIR / f"{kind}.webm"), "-t", f"{hold:.3f}",
         "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}:flags=lanczos,format=yuv420p", *x264(out)])
    return hold


def join(parts: list[tuple[Path, float]], fade: float, out: Path) -> float:
    inputs, filters = [], []
    for path, _ in parts:
        inputs += ["-i", str(path)]
    total = parts[0][1]
    prev = "0:v"
    for i in range(1, len(parts)):
        offset = total - fade
        label = f"x{i}"
        filters.append(f"[{prev}][{i}:v]xfade=transition=fade:duration={fade}:offset={offset:.3f}[{label}]")
        prev = label
        total = offset + parts[i][1]
    filters.append(f"[{prev}]format=yuv420p[out]")
    run([*inputs, "-filter_complex", ";".join(filters), "-map", "[out]", *x264(out)])
    return total


def check_frames(video: Path, names: list[str], parts: list[tuple[Path, float]], fade: float, tag: str) -> list[Path]:
    """Extract the middle and last-but-a-bit frame of every scene for review."""
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    frames, t = [], 0.0
    for name, (_, dur) in zip(names, parts):
        for label, at in (("mid", t + dur / 2), ("late", t + dur - fade - 0.15)):
            frame = FRAMES_DIR / f"{tag}-{name}-{label}.png"
            run(["-ss", f"{max(0, at):.3f}", "-i", str(video), "-frames:v", "1", str(frame)])
            frames.append(frame)
        t += dur - fade
    return frames


def main() -> None:
    manifest = json.loads((CLIPS_DIR / "manifest.json").read_text())
    SCENE_DIR.mkdir(parents=True, exist_ok=True)

    # Full promo.
    parts = [(SCENE_DIR / "title.mp4", render_card("title", 3.6, SCENE_DIR / "title.mp4"))]
    for name in MAIN_ORDER:
        out = SCENE_DIR / f"{name}.mp4"
        parts.append((out, render_scene(name, MAIN_CUT[name], manifest, out)))
        print(f"  scene {name:<11} {parts[-1][1]:5.2f}s")
    parts.append((SCENE_DIR / "end.mp4", render_card("end", 4.6, SCENE_DIR / "end.mp4")))
    promo = PROMO_DIR / "loomed-promo.mp4"
    total = join(parts, FADE, promo)
    print(f"Promo: {promo} ({total:.2f}s planned, {probe_duration(promo):.2f}s actual)")
    names = ["title", *MAIN_ORDER, "end"]
    check_frames(promo, names, parts, FADE, "promo")

    # Poster: the quiz scene near its end (laptop chart + phone side by side).
    t, poster_at = 0.0, 0.0
    for name, (_, dur) in zip(names, parts):
        if name == "quiz":
            poster_at = t + dur - FADE - 0.4
        t += dur - FADE
    run(["-ss", f"{poster_at:.3f}", "-i", str(promo), "-frames:v", "1", str(PROMO_DIR / "loomed-poster.png")])

    # 15-second teaser.
    tparts = [(SCENE_DIR / "t-title.mp4", render_card("title", 2.4, SCENE_DIR / "t-title.mp4"))]
    for name in TEASER_ORDER:
        out = SCENE_DIR / f"t-{name}.mp4"
        tparts.append((out, render_scene(name, TEASER_CUT[name], manifest, out)))
    used = sum(d for _, d in tparts) - TEASER_FADE * len(tparts)
    end_hold = round(TEASER_LENGTH - used, 3)
    tparts.append((SCENE_DIR / "t-end.mp4", render_card("end", end_hold, SCENE_DIR / "t-end.mp4")))
    teaser = PROMO_DIR / "loomed-teaser.mp4"
    ttotal = join(tparts, TEASER_FADE, teaser)
    print(f"Teaser: {teaser} ({ttotal:.2f}s planned, {probe_duration(teaser):.2f}s actual)")
    check_frames(teaser, ["title", *TEASER_ORDER, "end"], tparts, TEASER_FADE, "teaser")
    print(f"Review frames in {FRAMES_DIR}")


if __name__ == "__main__":
    main()
