#!/usr/bin/env python3
"""Render a demo clip of the eye offline (no screen capture): frames -> ffmpeg.

    python3 tools/render_demo.py out.mp4 [seconds] [width] [height]

A fake cursor wanders around and rests now and then, so the clip shows the
big eye and the small eyes following, blinking, glancing around on their own,
and a tour of the styles, colours and eye counts (up to 24). Needs numpy, pycairo and ffmpeg.
"""
import math
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cairo  # noqa: E402
from eye_core import CH, CHARS, CW, Eye, EyeState, Gaze, SmallEyes, big_scale  # noqa: E402

FPS = 30


def build_atlas(font="Noto Sans Mono"):
    glyphs = []
    for ch in dict.fromkeys(CHARS):
        surf = cairo.ImageSurface(cairo.FORMAT_A8, CW, CH)
        cr = cairo.Context(surf)
        cr.select_font_face(font, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(13)
        cr.move_to((CW - cr.text_extents(ch).x_advance) / 2, CH - 3.5)
        cr.show_text(ch)
        surf.flush()
        a = np.frombuffer(surf.get_data(), np.uint8).reshape(CH, surf.get_stride())[:, :CW]
        glyphs.append(a.copy())
    glyphs.sort(key=lambda a: int(a.sum()))
    return np.stack(glyphs)


# (from second, label, big style, small style, eye colour, iris colour or None, small eyes)
SCENES = [
    (0, "human", "human", "human", (205, 22, 42), None, 4),
    (5, "vampire + mix", "vampire", "mix", (205, 22, 42), None, 6),
    (10, "demon \u00b7 8 eyes", "demon", "demon", (155, 48, 255), (255, 45, 149), 8),
    (14, "machine \u00b7 12 eyes", "machine", "machine", (42, 107, 255), (0, 229, 255), 12),
    (18, "cat + reptile", "cat", "reptile", (224, 176, 32), (57, 255, 20), 12),
    (22, "shadow", "shadow", "shadow", (205, 22, 42), None, 12),
    (26, "alucard \u00b7 24 eyes", "alucard", "alucard", (150, 0, 12), (255, 20, 30), 24),
]


def scene(t):
    return [s for s in SCENES if s[0] <= t][-1]


def cursor_path(t, w, h):
    """Wander, rest for a while (idle glances), dart to a corner, repeat."""
    p = t % 9
    if p < 5:
        return (w * (0.5 + 0.42 * math.sin(t * 0.9)), h * (0.5 + 0.38 * math.sin(t * 1.7 + 1)))
    if p < 6:
        return (w * 0.1, h * 0.15)
    return (w * 0.82, h * 0.78)


def label(frame, text):
    """HUD-style caption in the top-left corner."""
    h, w, _ = frame.shape
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 420, 56)
    cr = cairo.Context(surf)
    cr.select_font_face("JetBrains Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(26)
    cr.set_source_rgb(0, 0.9, 1)
    cr.move_to(16, 38)
    cr.show_text("\u25c9 " + text)
    cr.set_line_width(2)
    cr.move_to(4, 4); cr.line_to(4, 22); cr.move_to(4, 4); cr.line_to(22, 4)
    cr.stroke()
    surf.flush()
    a = np.frombuffer(surf.get_data(), np.uint8).reshape(56, surf.get_stride() // 4, 4)[:, :420]
    sub = frame[12:68, 12:432]
    alpha = a[..., 3:4].astype(np.uint16)
    sub[:] = (sub * (255 - alpha) // 255 + a[..., 2::-1]).astype(np.uint8)   # premultiplied


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "demo.mp4"
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 32
    w = int(sys.argv[3]) if len(sys.argv) > 3 else 1920
    h = int(sys.argv[4]) if len(sys.argv) > 4 else 1080
    atlas = build_atlas()
    cols, rows = w // CW, h // CH
    gaze, st = Gaze(), EyeState()
    t0 = st.now = 1000.0
    st.last_move = st.blink_at = t0
    rng = np.random.default_rng(5)
    count = None

    def build(n, now):
        """Big eye sized for n small eyes, and the small eyes, on the clip's clock."""
        eye = Eye(cols, rows, 1337, atlas.shape[0], big_scale(n))
        eye.next_glitch = now + 2.5
        small = SmallEyes(cols, rows, atlas.shape[0], 1337, n, big_scale(n))
        for it in small.items:
            s_ = it["st"]
            s_.now = s_.last_move = now
            s_.blink_at = now + rng.uniform(0.5, 6)
            it["eye"].next_glitch = now + rng.uniform(3, 12)
        return eye, small
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{cols * CW}x{rows * CH}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", out],
                          stdin=subprocess.PIPE)
    for i in range(int(secs * FPS)):
        now = t0 + i / FPS
        for k in range(2):                                   # state at 60 Hz
            st.update(now - (1 - k) / 60, cursor_path(now - t0, w, h))
        gaze.update(st.look, w / 2, h / 2, h, 1 / FPS)
        sc = scene(now - t0)
        if sc[6] != count:
            count = sc[6]
            eye, small = build(count, now)
        eye.set_style(sc[2]); eye.set_color(sc[4]); eye.set_iris_color(sc[5])
        small.set_style(sc[3]); small.set_color(sc[4]); small.set_iris_color(sc[5])
        small.step(now, st.cur, 0, 0, h, 1 / FPS)
        idx, packed = eye.render(gaze.yaw, gaze.pitch, st.open, st.pupil, now, st.agitation)
        small.composite(idx, packed)
        rgb = np.stack([(packed >> 16) & 255, (packed >> 8) & 255, packed & 255], -1).astype(np.uint16)
        big = rgb.repeat(CH, 0).repeat(CW, 1)
        mask = atlas[idx].transpose(0, 2, 1, 3).reshape(rows * CH, cols * CW)
        frame = (big * mask[..., None].astype(np.uint16) // 255).astype(np.uint8)
        label(frame, sc[1])
        ff.stdin.write(frame.tobytes())
    ff.stdin.close()
    ff.wait()
    print(out)


if __name__ == "__main__":
    main()
