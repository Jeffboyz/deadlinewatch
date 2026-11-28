#!/usr/bin/env python3
"""Build the DeadlineWatch demo video from REAL runs.

Method (kept honest on purpose):
1. Set up a throwaway demo workdir with the real package, the real
   live sources.json and an empty library.
2. Run the actual CLI three times, capturing genuine stdout with
   timestamps: (A) one full unattended LIVE run, (B) `cat digest.md`,
   (C) a second run with the kill switch engaged
   (DEADLINEWATCH_STOP=1), then `tail` of the JSONL audit trace.
3. Render those captured lines as a terminal replay (PIL) and encode
   with ffmpeg. Long network pauses are trimmed to <=2s of screen
   time; no output is invented, reordered or edited.

Output: ../files/demo-video.mp4  (1280x720, must stay under 3 minutes)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

from PIL import Image, ImageDraw, ImageFont

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(REPO, "work", "demo")
FRAMES = os.path.join(DEMO, "frames")
OUT = os.path.join(REPO, "files", "demo-video.mp4")

W, H = 1280, 720
FPS = 12
BG = (11, 14, 20)
BAR = (22, 27, 34)
FG = (214, 222, 235)
DIM = (122, 134, 153)
GREEN = (63, 185, 80)
RED = (248, 81, 73)
YELLOW = (210, 153, 34)
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SANS_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
EMOJI = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"

FONT = ImageFont.truetype(MONO, 16)
FONT_B = ImageFont.truetype(MONO_B, 16)
CHAR_W = FONT.getlength("M")
LINE_H = 22
TOP = 52
LEFT = 18
MAX_LINES = (H - TOP - 14) // LINE_H
WRAP = int((W - 2 * LEFT) / CHAR_W) - 1

_emoji_font = ImageFont.truetype(EMOJI, 109)  # this build's only strike size
_emoji_cache: dict[str, Image.Image] = {}


def is_emoji(ch: str) -> bool:
    return ord(ch) >= 0x1F000 or ord(ch) in (0x1FA78, 0x2728, 0x2B50)


def emoji_tile(ch: str, size: int) -> Image.Image | None:
    if ch in _emoji_cache:
        return _emoji_cache[ch]
    tile = Image.new("RGBA", (109, 109), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    try:
        d.text((0, 0), ch, font=_emoji_font, embedded_color=True)
    except Exception:
        return None
    tile = tile.resize((size, size), Image.LANCZOS)
    _emoji_cache[ch] = tile
    return tile


def draw_line(img: Image.Image, x: int, y: int, text: str,
              color=FG, font=FONT) -> None:
    """Draw one display line, rendering emoji via Noto Color Emoji."""
    d = ImageDraw.Draw(img)
    cx = float(x)
    run = ""
    def flush(run_text: str, at_x: float) -> float:
        if run_text:
            d.text((at_x, y), run_text, font=font, fill=color)
            return at_x + font.getlength(run_text)
        return at_x
    for ch in text:
        if ch in ("​", "️"):  # zero-width space / variation selector
            continue
        if is_emoji(ch):
            cx = flush(run, cx)
            run = ""
            tile = emoji_tile(ch, LINE_H - 4)
            if tile is not None:
                img.paste(tile, (int(cx) + 1, y + 2), tile)
            cx += CHAR_W * 2
        else:
            run += ch
    flush(run, cx)


def wrap_line(text: str, width: int = WRAP) -> list[str]:
    """Wrap by characters (terminal-style), continuation indented."""
    if len(text) <= width:
        return [text]
    out, rest = [], text
    while len(rest) > width:
        out.append(rest[:width])
        rest = "  " + rest[width:]
    out.append(rest)
    return out


# ---------------------------------------------------------------- capture

def run_capture(argv, cwd, env_extra=None, prompt=None):
    """Run a command, return [(offset_seconds, line)] of its stdout."""
    env = dict(os.environ)
    env.pop("GEMINI_API_KEY", None)
    env.pop("DEADLINEWATCH_STOP", None)
    env["PYTHONPATH"] = cwd
    if env_extra:
        env.update(env_extra)
    events = []
    if prompt:
        events.append((0.0, ("CMD", prompt)))
    start = time.monotonic()
    proc = subprocess.Popen(
        argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, bufsize=1,
    )
    for line in proc.stdout:
        events.append((time.monotonic() - start, ("OUT", line.rstrip("\n"))))
    proc.wait()
    return events, proc.returncode


def setup_demo():
    if os.path.exists(DEMO):
        shutil.rmtree(DEMO)
    os.makedirs(DEMO)
    shutil.copytree(os.path.join(REPO, "deadlinewatch"),
                    os.path.join(DEMO, "deadlinewatch"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("sources.json", "config.json"):
        shutil.copy(os.path.join(REPO, name), os.path.join(DEMO, name))
    with open(os.path.join(DEMO, "library.json"), "w") as f:
        json.dump({"events": [], "changelog": []}, f)


def compress(events, gap_cap):
    """Map real offsets to screen offsets, capping pauses at gap_cap."""
    out, screen_t, last_real = [], 0.0, None
    for real_t, item in events:
        if last_real is not None:
            screen_t += min(real_t - last_real, gap_cap)
        out.append((screen_t, item))
        last_real = real_t
    return out, screen_t


# ---------------------------------------------------------------- render

def base_frame(title: str) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 36], fill=BAR)
    for i, c in enumerate(((248, 81, 73), (210, 153, 34), (63, 185, 80))):
        d.ellipse([16 + i * 22, 11, 30 + i * 22, 25], fill=c)
    d.text((92, 10), title, font=FONT, fill=DIM)
    return img


def card(lines, seconds, frames, start_idx, big=False):
    img = base_frame("deadlinewatch — demo")
    d = ImageDraw.Draw(img)
    y = 190 if big else 240
    for text, font, color in lines:
        w = font.getlength(text)
        d.text(((W - w) / 2, y), text, font=font, fill=color)
        y += int(font.size * 1.9)
    n = int(seconds * FPS)
    for i in range(n):
        img.save(os.path.join(FRAMES, f"frame{start_idx + i:05d}.png"))
    return start_idx + n


def render_segment(events, seconds, frames, start_idx, title):
    """events: [(screen_t, (kind, text))]; returns next frame index."""
    display = []  # (appear_t, kind, text) already wrapped
    for t, (kind, text) in events:
        if kind == "CMD":
            display.append((t, kind, text))
        else:
            for piece in wrap_line(text):
                display.append((t, kind, piece))
    n = int(seconds * FPS)
    for i in range(n):
        t = i / FPS
        img = base_frame(title)
        visible = [d for d in display if d[0] <= t][-MAX_LINES:]
        y = TOP
        for _, kind, text in visible:
            if kind == "CMD":
                draw_line(img, LEFT, y, "$ ", color=GREEN, font=FONT_B)
                draw_line(img, LEFT + CHAR_W * 2, y, text, color=(255, 255, 255),
                          font=FONT_B)
            else:
                color = FG
                if "injection_attempt" in text or "page_quarantined" in text:
                    color = YELLOW
                elif "verify: verified" in text or "run_end: complete" in text:
                    color = GREEN
                elif "fetch: failed" in text or "stopped" in text:
                    color = RED
                draw_line(img, LEFT, y, text, color=color)
            y += LINE_H
        # blinking cursor on the last visible line
        if int(t * 2) % 2 == 0 and visible:
            cx = LEFT + CHAR_W * (len(visible[-1][2]) + (2 if visible[-1][1] == "CMD" else 0))
            cy = TOP + (len(visible) - 1) * LINE_H
            if cx < W - 20:
                ImageDraw.Draw(img).rectangle([cx + 2, cy + 3, cx + 11, cy + 19],
                                              fill=FG)
        img.save(os.path.join(FRAMES, f"frame{start_idx + i:05d}.png"))
    return start_idx + n


def main():
    setup_demo()
    print("== segment A: live run ==")
    ev_a, rc_a = run_capture(
        [sys.executable, "-m", "deadlinewatch", "run"], DEMO,
        prompt="python3 -m deadlinewatch run   # one trigger — zero human input",
    )
    print(f"   rc={rc_a}, {len(ev_a)} lines")
    with open(os.path.join(DEMO, "digest.md")) as f:
        digest_lines = f.read().splitlines()
    ev_b = [(0.0, ("CMD", "cat digest.md"))]
    ev_b += [(0.35 + i * 0.16, ("OUT", ln)) for i, ln in enumerate(digest_lines)]

    print("== segment C: kill switch ==")
    ev_c, rc_c = run_capture(
        [sys.executable, "-m", "deadlinewatch", "run"], DEMO,
        env_extra={"DEADLINEWATCH_STOP": "1"},
        prompt="DEADLINEWATCH_STOP=1 python3 -m deadlinewatch run",
    )
    with open(os.path.join(DEMO, "trace.jsonl")) as f:
        tail = [ln.rstrip("\n") for ln in f.readlines()[-2:]]
    base_t = ev_c[-1][0] + 0.8
    ev_c.append((base_t, ("CMD", "tail -n 2 trace.jsonl   # the audit trail, as JSONL")))
    for i, ln in enumerate(tail):
        ev_c.append((base_t + 0.4 + i * 0.5, ("OUT", ln)))
    print(f"   rc={rc_c}, {len(ev_c)} lines")

    with open(os.path.join(DEMO, "library.json")) as f:
        n_events = len(json.load(f)["events"])
    out_a = [text for _, (kind, text) in ev_a if kind == "OUT"]
    n_quarantined = sum("page_quarantined" in t for t in out_a)
    n_failed = sum("fetch: failed" in t for t in out_a)
    facts1 = f"This run: {n_events} real deadlines verified into the library,"
    facts2 = (
        f"{n_quarantined} page(s) quarantined for prompt injection, "
        f"{n_failed} source(s) refused — and the trace says why."
    )

    ev_a, dur_a = compress(ev_a, gap_cap=2.6)
    ev_c, dur_c = compress(ev_c, gap_cap=1.0)
    dur_b = 0.35 + len(digest_lines) * 0.16 + 3.2

    os.makedirs(FRAMES, exist_ok=True)
    idx = 0
    idx = card([
        ("DeadlineWatch", ImageFont.truetype(SANS_B, 58), FG),
        ("An autonomous agent that watches competition deadlines",
         ImageFont.truetype(SANS, 24), DIM),
        ("Agentware 2026 · Track: Research & Study",
         ImageFont.truetype(SANS, 24), DIM),
        ("One trigger. Zero human input. Every decision traced.",
         ImageFont.truetype(SANS_B, 24), GREEN),
    ], 3.6, FRAMES, idx, big=True)
    idx = render_segment(ev_a, dur_a + 2.6, FRAMES, idx,
                         "deadlinewatch — LIVE run (real sources, real output)")
    idx = render_segment(ev_b, dur_b, FRAMES, idx,
                         "deadlinewatch — the digest it wrote")
    idx = render_segment(ev_c, dur_c + 1.8, FRAMES, idx,
                         "deadlinewatch — kill switch + audit trail")
    idx = card([
        ("It never invents a date.", ImageFont.truetype(SANS_B, 40), FG),
        (facts1, ImageFont.truetype(SANS, 23), DIM),
        (facts2, ImageFont.truetype(SANS, 23), DIM),
        ("Full audit trail: trace.jsonl · Safety model: SAFETY.md",
         ImageFont.truetype(SANS, 23), GREEN),
    ], 5.0, FRAMES, idx, big=True)

    total_s = idx / FPS
    print(f"frames={idx} duration={total_s:.1f}s")
    if total_s > 175:
        print("WARNING: over target duration", file=sys.stderr)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    subprocess.run([
        "ffmpeg", "-y", "-framerate", str(FPS), "-i",
        os.path.join(FRAMES, "frame%05d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
        "-movflags", "+faststart", OUT,
    ], check=True, capture_output=True)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
