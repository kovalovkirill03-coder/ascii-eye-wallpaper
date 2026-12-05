#!/usr/bin/env python3
"""Crimson ASCII eye — live wallpaper for Hyprland / wlroots (Linux front-end).

One eye per monitor (layer-shell, below windows). The eyes follow the global
cursor (read from the Hyprland IPC socket), blink, dilate and glitch.
Optional: two small manga-style eye tiles in the top bar (EYE_BAR=0 disables,
EYE_BAR_X / EYE_BAR_Y set their position).
Run through the `eye-wallpaper` launcher (it preloads gtk4-layer-shell).
"""
import math
import os
import socket
import sys
import time

import cairo
import gi
import numpy as np

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eye_config  # noqa: E402
from eye_core import CH, CHARS, CW, Eye, EyeState, Gaze, SmallEyes, big_scale, eye_dirty  # noqa: E402

STATE_HZ = 60           # cursor / blink / pupil state updates
TARGET_FPS = 30         # desktop eye renders aligned to vblank near this rate
SMALL_FPS = float(os.environ.get("EYE_SMALL_FPS", 15))   # redraws when only small eyes move
FONT = "Noto Sans Mono"


def build_atlas():
    """Glyph alpha masks sorted by ink coverage: shape (n, CH, CW)."""
    glyphs = []
    for ch in dict.fromkeys(CHARS):
        surf = cairo.ImageSurface(cairo.FORMAT_A8, CW, CH)
        cr = cairo.Context(surf)
        cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(13)
        adv = cr.text_extents(ch).x_advance
        cr.move_to((CW - adv) / 2, CH - 3.5)
        cr.show_text(ch)
        surf.flush()
        stride = surf.get_stride()
        a = np.frombuffer(surf.get_data(), np.uint8).reshape(CH, stride)[:, :CW].copy()
        glyphs.append(a)
    glyphs.sort(key=lambda a: a.sum())
    return np.stack(glyphs)


# ---------------------------------------------------------------- cursor
def hypr_socket_path():
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "hypr", sig, ".socket.sock")


def cursor_pos(path):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.05)
            s.connect(path)
            s.sendall(b"cursorpos")
            data = s.recv(64).decode()
        x, y = data.split(",")
        return float(x), float(y)
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- GTK
class EyeView(Gtk.DrawingArea):
    def __init__(self, app, monitor, seed):
        super().__init__()
        self.app, self.monitor, self.seed = app, monitor, seed
        self.eye = None
        self.small = None
        self.gaze = Gaze()
        self.key = None
        self.last_ft = None
        self.set_draw_func(self.on_draw)
        self.add_tick_callback(self.on_tick)

    def on_tick(self, _widget, clock):
        """Driven by the monitor's frame clock, so frames land on vblanks evenly."""
        ft = clock.get_frame_time() / 1e6
        hz = (self.monitor.get_refresh_rate() or 60000) / 1000
        if self.last_ft is not None and ft - self.last_ft < 1 / TARGET_FPS - 0.5 / hz:
            return True
        dt = 1 / TARGET_FPS if self.last_ft is None else min(0.2, ft - self.last_ft)
        self.last_ft = ft
        g = self.monitor.get_geometry()
        self.gaze.update(self.gaze.look_for(self.app.st, g.x, g.y, g.width, g.height), g.x + g.width / 2, g.y + g.height / 2, g.height, dt)
        dirty, self.key = eye_dirty(self.eye, self.app.st, self.gaze, self.key)
        if self.small is not None:
            w, h = self.get_width(), self.get_height()
            ox = g.x + (w - self.eye.cols * CW) // 2
            oy = g.y + (h - self.eye.rows * CH) // 2
            if self.small.step(self.app.st.now, self.app.st.cur, ox, oy, g.height, dt):
                # small eyes alone (idle glances never stop): a lower rate is enough
                dirty |= ft - getattr(self, "last_draw", 0.0) >= 1 / SMALL_FPS - 0.5 / hz
        if dirty:
            self.last_draw = ft
            self.queue_draw()
        return True

    def small_n(self, cols, rows):
        """How many small eyes fit for the current setting (cached per setting)."""
        key = (cols, rows, self.app.cfg["extra"])
        if getattr(self, "_small_key", None) != key:
            self._small_key = key
            self._small_n = len(SmallEyes(cols, rows, 1, 0, key[2], big_scale(key[2])).items) if key[2] else 0
        return self._small_n

    def on_draw(self, _area, cr, w, h):
        cols, rows = w // CW, h // CH
        if cols < 10 or rows < 5:
            return
        cfg = self.app.cfg
        scale = big_scale(cfg["extra"])
        if self.eye is None or (self.eye.cols, self.eye.rows, self.eye.scale) != (cols, rows, scale):
            self.eye = Eye(cols, rows, self.seed, ATLAS.shape[0], scale)
            self.small = None
        if self.small is None or len(self.small.items) != self.small_n(cols, rows):
            self.small = SmallEyes(cols, rows, ATLAS.shape[0], self.seed, cfg["extra"], scale)
        self.eye.set_color(eye_config.hex_rgb(cfg["color"]))
        self.small.set_color(eye_config.hex_rgb(cfg["small_color"]))
        self.eye.set_style(cfg["style"])
        self.eye.set_iris_color(eye_config.hex_rgb(cfg["iris"]) if cfg["iris"] else None)
        self.small.set_iris_color(
            eye_config.hex_rgb(cfg["small_iris"]) if cfg["small_iris"] else None)
        self.small.set_style(cfg["small_style"])
        st = self.app.st
        idx, packed = self.eye.render(self.gaze.yaw, self.gaze.pitch, st.open, st.pupil,
                                      st.now, st.agitation)
        self.small.composite(idx, packed)
        # fresh buffers every frame: GTK may keep snapshots of the previous surfaces
        maskbuf = np.empty((rows * CH, cols * CW), np.uint8)
        maskbuf.reshape(rows, CH, cols, CW)[...] = ATLAS[idx].transpose(0, 2, 1, 3)
        colbuf = np.ascontiguousarray(packed, np.uint32)
        mask = cairo.ImageSurface.create_for_data(
            maskbuf, cairo.FORMAT_A8, cols * CW, rows * CH, cols * CW)
        colsurf = cairo.ImageSurface.create_for_data(
            colbuf, cairo.FORMAT_RGB24, cols, rows, cols * 4)

        cr.set_source_rgb(0, 0, 0)
        cr.paint()
        cr.translate((w - cols * CW) // 2, (h - rows * CH) // 2)
        pat = cairo.SurfacePattern(colsurf)
        pat.set_filter(cairo.FILTER_NEAREST)
        pat.set_matrix(cairo.Matrix(1 / CW, 0, 0, 1 / CH, 0, 0))
        cr.set_source(pat)
        cr.mask_surface(mask, 0, 0)
        cr.set_source_rgb(0, 0, 0)               # drop references to the surfaces
        mask.finish()
        colsurf.finish()


# ---------------------------------------------------------------- bar eyes
BAR_X = int(os.environ.get("EYE_BAR_X", 560))   # left edge of the tiles, px from monitor left
BAR_Y = int(os.environ.get("EYE_BAR_Y", 3))     # top margin (waybar: y=3, 29 px tall)
TILE_W, TILE_H, TILE_GAP = 62, 29, 6
BAR_W, BAR_H = 2 * TILE_W + TILE_GAP, TILE_H


def make_strands(seed, w, h):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(18):
        x0 = rng.uniform(-0.2, 1.2) * w
        x1 = x0 + rng.uniform(-0.45, 0.25) * w
        y1 = rng.uniform(0.25, 1.15) * h
        cx, cy = (x0 + x1) / 2 + rng.uniform(-0.15, 0.15) * w, y1 * 0.45
        shade = float(rng.choice([1.0, 0.97, 0.9, 0.55, 0.3, 0.15]))
        out.append((x0, -2.0, cx, cy, x1, y1, rng.uniform(0.3, 1.1), shade,
                    bool(rng.random() < 0.28)))
    return out


def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def _draw_eye_raw(cr, w, h, ox, oy, open_, strands, narrow=0.0):
    """High-contrast dark cel style: face almost black, a glowing white eye
    slit crossed by thin lid-fold lines, small dim iris, hard white cheek
    highlight, black hair with jagged grey-blue sheen. Outer corner at +x."""
    INK = (0.02, 0.02, 0.04)
    rounded(cr, 0.5, 0.5, w - 1, h - 1, 6)
    cr.save()
    cr.clip_preserve()
    cr.set_source_rgb(0.07, 0.07, 0.10)
    cr.fill()
    cr.set_line_join(cairo.LINE_JOIN_MITER)

    ex, ey, a = w * 0.52, h * 0.62, w * 0.31
    op = max(open_, 0.04)
    hu, hl = h * 0.20 * op, h * 0.12 * op
    ix, iy = ex + ox, ey - hu * 0.1 + oy

    # hard white highlight on the cheekbone / skin under the eye
    cr.move_to(ex - a * 0.9, ey + h * 0.20)
    cr.line_to(ex + a * 0.6, ey + h * 0.14)
    cr.line_to(ex + a * 1.25, ey - h * 0.02)
    cr.line_to(ex + a * 1.05, ey + h * 0.17)
    cr.line_to(ex + a * 0.2, ey + h * 0.33)
    cr.line_to(ex - a * 0.5, ey + h * 0.30)
    cr.close_path()
    cr.set_source_rgb(0.80, 0.78, 0.84)
    cr.fill()
    cr.move_to(ex - a * 0.6, ey + h * 0.24)                    # shadow cut into it
    cr.line_to(ex + a * 0.7, ey + h * 0.17)
    cr.line_to(ex + a * 0.1, ey + h * 0.27)
    cr.close_path()
    cr.set_source_rgb(0.07, 0.07, 0.10)
    cr.fill()

    # sharp, angular manga eye: straight segments, no ovals
    pin = (ex - a, ey + 0.5)                       # inner corner
    ppk = (ex - a * 0.45, ey - hu * 1.25)          # sharp peak of the upper lid
    pout = (ex + a * 1.1, ey - hu * 0.35)          # pointed outer corner
    plow = (ex - a * 0.1, ey + hl * 1.1)           # lowest point of the lower lid

    def opening():
        cr.move_to(*pin)
        cr.line_to(*ppk)
        cr.line_to(*pout)
        cr.line_to(ex + a * 0.45, ey + hl * 0.9)
        cr.line_to(*plow)
        cr.close_path()

    opening()
    cr.save()
    cr.clip()
    cr.set_source_rgb(0.93, 0.93, 0.96)
    cr.paint()
    r = h * 0.21
    cr.arc(ix, iy, r, 0, 2 * math.pi)                           # manga iris
    cr.set_source_rgb(0.80, 0.80, 0.85)
    cr.fill()
    for rr, lw in ((0.98, 1.0), (0.62, 0.3)):                    # rings
        cr.arc(ix, iy, r * rr, 0, 2 * math.pi)
        cr.set_source_rgb(*INK)
        cr.set_line_width(lw)
        cr.stroke()
    cr.save()                                                   # hatching in the iris
    cr.arc(ix, iy, r, 0, 2 * math.pi)
    cr.clip()
    for k in range(-6, 7):
        cr.move_to(ix + k * 1.4 - r, iy - r)
        cr.line_to(ix + k * 1.4 + r * 0.4, iy + r * 0.1)
    cr.set_source_rgba(*INK, 0.35)
    cr.set_line_width(0.3)
    cr.stroke()
    cr.restore()
    cr.arc(ix, iy, r * 0.22, 0, 2 * math.pi)
    cr.set_source_rgb(*INK)
    cr.fill()
    cr.move_to(ix - r * 0.45, iy - r * 0.35)                    # sharp glint
    cr.line_to(ix - r * 0.15, iy - r * 0.45)
    cr.line_to(ix - r * 0.3, iy - r * 0.1)
    cr.close_path()
    cr.set_source_rgb(1, 1, 1)
    cr.fill()
    cr.move_to(pin[0], pin[1] - hu * 0.7)                       # hard lid shadow
    cr.line_to(ppk[0], ppk[1] + hu * 0.55)
    cr.line_to(pout[0], pout[1] + hu * 0.2)
    cr.line_to(w, 0)
    cr.line_to(0, 0)
    cr.close_path()
    cr.set_source_rgba(0.12, 0.12, 0.18, 0.85)
    cr.fill()
    cr.restore()

    # ink: blade-like upper lid (thick at the peak, tapering to a long tail)
    cr.move_to(pin[0] - 0.5, pin[1] + 0.3)
    cr.line_to(ppk[0] - 0.3, ppk[1] - 1.6)
    cr.line_to(pout[0] + 3.5, pout[1] - 1.8)                     # tail past the corner
    cr.line_to(pout[0], pout[1] + 0.3)
    cr.line_to(ppk[0] + 0.5, ppk[1] + 0.9)
    cr.close_path()
    cr.set_source_rgb(*INK)
    cr.fill()
    cr.move_to(ex + a * 0.45, ey + hl * 0.9)                    # lower lid
    cr.line_to(plow[0], plow[1])
    cr.set_line_width(0.9)
    cr.stroke()
    cr.move_to(pin[0] + a * 0.05, ppk[1] - 2.6)                  # angular lid fold
    cr.line_to(ppk[0] + a * 0.15, ppk[1] - 3.4)
    cr.line_to(pout[0] - a * 0.05, pout[1] - 3.6)
    cr.set_source_rgb(0.75, 0.75, 0.82)
    cr.set_line_width(0.7)
    cr.stroke()
    cr.move_to(ppk[0] - a * 0.1, ppk[1] - 5.8)                   # angular brow
    cr.line_to(pout[0] + a * 0.1, pout[1] - 8.0)
    cr.line_to(pout[0] + a * 0.05, pout[1] - 6.3)
    cr.line_to(ppk[0] - a * 0.05, ppk[1] - 4.6)
    cr.close_path()
    cr.set_source_rgb(*INK)
    cr.fill()

    # black hair mass on top with jagged grey-blue sheen, locks falling over
    cr.move_to(-1, -1)
    cr.line_to(w + 1, -1)
    cr.line_to(w + 1, h * 0.12)
    for k in range(9, -1, -1):
        x = w * k / 9
        cr.line_to(x + w / 18, h * (0.20 + 0.06 * (k % 2)))
        cr.line_to(x, h * 0.10)
    cr.close_path()
    cr.set_source_rgb(*INK)
    cr.fill()
    rng = np.random.default_rng(int(abs(strands[0][0]) * 100))    # jagged sheen
    for _ in range(5):
        x = rng.uniform(0.02, 0.85) * w
        y = rng.uniform(0.03, 0.10) * h
        pts = [(x, y)]
        for _k in range(int(rng.integers(3, 6))):
            x += rng.uniform(1.5, 3.5)
            y = rng.uniform(0.02, 0.17) * h
            pts.append((x, y))
        cr.move_to(*pts[0])
        for px, py in pts[1:]:
            cr.line_to(px, py)
        cr.line_to(pts[-1][0] - 1.0, pts[-1][1] - 1.2)
        for px, py in reversed(pts[:-1]):
            cr.line_to(px - 0.4, py - 1.4)
        cr.close_path()
        cr.set_source_rgb(0.38, 0.40, 0.50)
        cr.fill()
    for x0, _y0, cx, _cy, x1, y1, lw, sh, fr in strands[:7]:
        tip_y = min(h + 2, y1 * 1.05)
        half = 0.8 + lw * 1.4
        cr.move_to(x0 - half, -1)
        cr.line_to(cx - half * 0.4, tip_y * 0.5)
        cr.line_to(x1, tip_y)
        cr.line_to(cx + half * 0.4, tip_y * 0.5)
        cr.line_to(x0 + half, -1)
        cr.close_path()
        cr.set_source_rgb(*INK)
        cr.fill()

    cr.restore()
    rounded(cr, 0.5, 0.5, w - 1, h - 1, 6)
    cr.set_source_rgb(0.18, 0.18, 0.24)
    cr.set_line_width(1.0)
    cr.stroke()


OLD_TINT = np.array([0.80, 0.90, 1.0], np.float32)   # B, G, R multipliers (cairo is BGRA): warm, yellowed
GRAIN_RNG = np.random.default_rng()


def draw_manga_eye(cr, w, h, ox, oy, open_, strands, narrow=0.0):
    """Draw the eye offscreen, then age it like an old cel/film frame:
    lower contrast and saturation, warm tint, softness and grain."""
    sf = 2 * max(1, round(abs(cr.get_matrix().xx)))
    W, H = int(w * sf), int(h * sf)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    c2 = cairo.Context(surf)
    c2.scale(sf, sf)
    _draw_eye_raw(c2, w, h, ox, oy, open_, strands, narrow)
    surf.flush()
    stride = surf.get_stride()
    buf = np.ndarray((H, stride // 4, 4), np.uint8, surf.get_data())[:, :W]
    px = buf.astype(np.float32) / 255.0
    rgb, al = px[..., :3], px[..., 3:4]
    lum = rgb @ np.array([0.114, 0.587, 0.299], np.float32)
    rgb = rgb * 0.55 + lum[..., None] * 0.45                   # desaturate
    rgb = rgb * 0.70 + 0.11 * al                               # flatten contrast, lift blacks
    rgb = rgb * OLD_TINT
    soft = (rgb + np.roll(rgb, 1, 0) + np.roll(rgb, 1, 1) + np.roll(rgb, -1, 1)) / 4
    rgb = rgb * 0.5 + soft * 0.5                               # slight softness
    rgb = rgb + (GRAIN_RNG.random(rgb.shape[:2], np.float32)[..., None] - 0.5) * 0.06 * al
    px[..., :3] = np.clip(rgb, 0, al)
    buf[...] = (px * 255 + 0.5).astype(np.uint8)
    surf.mark_dirty()
    cr.save()
    cr.scale(1 / sf, 1 / sf)
    cr.set_source_surface(surf, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_GOOD)
    cr.paint()
    cr.restore()


class BarEyes(Gtk.DrawingArea):
    """Two greyscale manga-eye tiles in the empty gap of the top bar."""

    def __init__(self, app, monitor):
        super().__init__()
        self.app, self.monitor = app, monitor
        self.off = [(0.0, 0.0), (0.0, 0.0)]
        self.strands = [make_strands(7, TILE_W, TILE_H), make_strands(11, TILE_W, TILE_H)]
        self.set_size_request(BAR_W, BAR_H)
        self.set_draw_func(self.on_draw)
        self.last_open = 1.0
        self.open = 1.0
        self.blink_at = time.monotonic() + 8
        self.blink_start = self.blink_dur = 0.0

    def _blink(self, now):
        if now >= self.blink_at:
            self.blink_start, self.blink_dur = now, 0.5
            self.blink_at = now + float(np.random.uniform(12.0, 28.0))
        if self.blink_dur and now - self.blink_start < self.blink_dur:
            self.open = abs(math.cos(math.pi * (now - self.blink_start) / self.blink_dur))
        else:
            self.blink_dur, self.open = 0.0, 1.0

    def update(self, cur, dt=0.05):
        self._blink(self.app.now)
        kk = 1 - math.exp(-1.45 * dt)                      # = 0.07 per step at 20 fps
        g = self.monitor.get_geometry()
        new = []
        for i, (ox, oy) in enumerate(self.off):
            cx = g.x + BAR_X + i * (TILE_W + TILE_GAP) + TILE_W / 2
            cy = g.y + BAR_Y + TILE_H * 0.6
            dx, dy = cur[0] - cx, cur[1] - cy
            d = math.hypot(dx, dy) or 1.0
            k = min(d / 60, 1.0)
            tx, ty = dx / d * TILE_W * 0.2 * k, dy / d * TILE_H * 0.05 * k
            if i == 0:
                tx = -tx                                  # left tile is mirrored
            new.append((ox + (tx - ox) * kk, oy + (ty - oy) * kk))
        moved = any(abs(a - b) > 0.05 for p, q in zip(new, self.off) for a, b in zip(p, q))
        if moved or self.open != self.last_open:
            self.off, self.last_open = new, self.open
            self.queue_draw()

    def on_draw(self, _area, cr, w, h):
        for i in range(2):
            cr.save()
            if i == 0:                                    # mirrored: outer corner on the left
                cr.translate(TILE_W, 0)
                cr.scale(-1, 1)
            else:
                cr.translate(TILE_W + TILE_GAP, 0)
            ox, oy = self.off[i]
            draw_manga_eye(cr, TILE_W, TILE_H, ox, oy, self.open, self.strands[i],
                           narrow=0.15)
            cr.restore()


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="local.eyewallpaper")
        self.windows = []
        self.sock = hypr_socket_path()
        self.st = EyeState()
        self.now = self.st.now
        self.cfg = eye_config.load()
        self.cfg_mtime = eye_config.mtime()

    def do_activate(self):
        if self.windows:
            return
        self.hold()
        css = Gtk.CssProvider()
        css.load_from_string("window.bar-eyes { background: transparent; }")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        mons = Gdk.Display.get_default().get_monitors()
        mons.connect("items-changed", lambda *_: GLib.idle_add(self.rebuild))
        self.rebuild()
        GLib.timeout_add(1000 // STATE_HZ, self.tick)
        GLib.timeout_add(500, self.watch_config)

    def watch_config(self):
        """Apply changes from the settings window live."""
        m = eye_config.mtime()
        if m != self.cfg_mtime:
            self.cfg_mtime = m
            old, self.cfg = self.cfg, eye_config.load()
            if old["bar"] != self.cfg["bar"]:
                self.rebuild()
            for w in self.windows:
                w.get_child().queue_draw()
        return True

    def rebuild(self):
        for w in self.windows:
            w.destroy()
        self.windows = []
        mons = Gdk.Display.get_default().get_monitors()
        for i in range(mons.get_n_items()):
            m = mons.get_item(i)
            win = Gtk.Window(application=self)
            LS.init_for_window(win)
            LS.set_namespace(win, "eye-wallpaper")
            LS.set_layer(win, LS.Layer.BOTTOM)
            LS.set_monitor(win, m)
            for e in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                LS.set_anchor(win, e, True)
            LS.set_exclusive_zone(win, -1)
            LS.set_keyboard_mode(win, LS.KeyboardMode.NONE)
            win.set_child(EyeView(self, m, seed=1337 + i))
            win.present()
            self.windows.append(win)
            if not self.cfg["bar"]:
                continue

            bar = Gtk.Window(application=self)
            bar.add_css_class("bar-eyes")
            LS.init_for_window(bar)
            LS.set_namespace(bar, "eye-wallpaper-bar")
            LS.set_layer(bar, LS.Layer.OVERLAY)
            LS.set_monitor(bar, m)
            LS.set_anchor(bar, LS.Edge.TOP, True)
            LS.set_anchor(bar, LS.Edge.LEFT, True)
            LS.set_margin(bar, LS.Edge.TOP, BAR_Y)
            LS.set_margin(bar, LS.Edge.LEFT, BAR_X)
            LS.set_exclusive_zone(bar, -1)
            LS.set_keyboard_mode(bar, LS.KeyboardMode.NONE)
            bar.set_child(BarEyes(self, m))
            bar.present()
            bar.get_surface().set_input_region(cairo.Region())   # click-through
            self.windows.append(bar)
        return False

    def tick(self):
        dt = self.st.update(time.monotonic(), cursor_pos(self.sock))
        self.now = self.st.now
        for w in self.windows:
            v = w.get_child()
            if isinstance(v, BarEyes):
                v.update(self.st.cur, dt)
        return True


ATLAS = build_atlas()

if __name__ == "__main__":
    App().run(None)
