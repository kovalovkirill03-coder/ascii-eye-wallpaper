#!/usr/bin/env python3
"""Render a demo clip of the eye offline (no screen capture): frames -> ffmpeg.

    python3 tools/render_demo.py out.mp4 [seconds] [width] [height]

A fake cursor wanders around and then stops, so the clip shows following,
blinking, idle saccades and glitches. Needs numpy, pycairo and ffmpeg.
"""
import math
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cairo  # noqa: E402
from eye_core import CH, CHARS, CW, Eye, EyeState, Gaze  # noqa: E402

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


def cursor_path(t, w, h):
    """Wander for 7 s, dart around, then rest (idle behaviour kicks in)."""
    if t < 7:
        return (w * (0.5 + 0.42 * math.sin(t * 0.9)), h * (0.5 + 0.38 * math.sin(t * 1.7 + 1)))
    if t < 8.5:
        return (w * 0.08, h * 0.12)
    return (w * 0.85, h * 0.8)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "demo.mp4"
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 14
    w = int(sys.argv[3]) if len(sys.argv) > 3 else 1920
    h = int(sys.argv[4]) if len(sys.argv) > 4 else 1080
    atlas = build_atlas()
    cols, rows = w // CW, h // CH
    eye, gaze, st = Eye(cols, rows, 1337, atlas.shape[0]), Gaze(), EyeState()
    t0 = st.now = 1000.0
    st.last_move = st.blink_at = t0
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{cols * CW}x{rows * CH}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", out],
                          stdin=subprocess.PIPE)
    for i in range(int(secs * FPS)):
        now = t0 + i / FPS
        for k in range(2):                                   # state at 60 Hz
            st.update(now - (1 - k) / 60, cursor_path(now - t0, w, h))
        gaze.update(st.look, w / 2, h / 2, h, 1 / FPS)
        idx, packed = eye.render(gaze.yaw, gaze.pitch, st.open, st.pupil, now, st.agitation)
        rgb = np.stack([(packed >> 16) & 255, (packed >> 8) & 255, packed & 255], -1).astype(np.uint16)
        big = rgb.repeat(CH, 0).repeat(CW, 1)
        mask = atlas[idx].transpose(0, 2, 1, 3).reshape(rows * CH, cols * CW)
        frame = (big * mask[..., None].astype(np.uint16) // 255).astype(np.uint8)
        ff.stdin.write(frame.tobytes())
    ff.stdin.close()
    ff.wait()
    print(out)


if __name__ == "__main__":
    main()
