#!/usr/bin/env python3
"""Settings window for the ASCII eye wallpaper (HUD style): on/off, colour wheel
for the big and the small eyes, number of eyes, bar tiles, wallpaper picker.
Changes are saved to the config file; the running wallpaper applies them live."""
import colorsys
import math
import os
import shutil
import subprocess
import sys

import cairo
import gi
import numpy as np

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import eye_config  # noqa: E402

LAUNCHER = os.path.join(DIR, "eye-wallpaper")
WALLPAPER_PICKER = os.environ.get(
    "EYE_WALLPAPER_PICKER", "qs -n -p ~/.config/quickshell/hyprquickpaper")
W, H = 640, 540
FONT = "JetBrains Mono"

CSS = """
window.hud { background: #07080b; color: #d6f7ff; font-family: "%(font)s", monospace; }
.hud-title { font-size: 17px; font-weight: 800; letter-spacing: 4px; color: #e9fbff; }
.hud-sub { font-size: 10px; letter-spacing: 3px; color: #5f7f8a; }
.hud-label { font-size: 11px; letter-spacing: 2px; color: #7fa6b3; }
.hud-hex { font-size: 13px; font-weight: 700; letter-spacing: 1px; }
button.hud-btn { background: rgba(0, 229, 255, 0.04); color: #bfefff; border-radius: 2px;
    border: 1px solid rgba(0, 229, 255, 0.35); box-shadow: none; padding: 6px 10px;
    font-size: 11px; letter-spacing: 2px; }
button.hud-btn:hover { background: rgba(0, 229, 255, 0.14); border-color: #00e5ff; }
button.hud-btn.on { background: rgba(0, 229, 255, 0.22); border-color: #00e5ff; color: #ffffff; }
button.target { padding: 8px 10px; }
switch { background: #10161b; border: 1px solid rgba(0, 229, 255, 0.35); border-radius: 2px; }
switch:checked { background: rgba(0, 229, 255, 0.45); }
switch slider { background: #d6f7ff; border-radius: 1px; min-width: 18px; min-height: 18px; }
scale trough { background: #10161b; min-height: 4px; border-radius: 0; }
scale highlight { background: #00e5ff; border-radius: 0; }
scale slider { background: #07080b; border: 2px solid #00e5ff; border-radius: 0;
    min-width: 14px; min-height: 14px; }
""" % {"font": FONT}


def running():
    return subprocess.run(["pgrep", "-f", "^python3 .*eye_linux.py"],
                          stdout=subprocess.DEVNULL).returncode == 0


def hex_hsv(h):
    r, g, b = (c / 255 for c in eye_config.hex_rgb(h))
    return colorsys.rgb_to_hsv(r, g, b)


def hsv_hex(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


# ---------------------------------------------------------------- colour wheel
class Wheel(Gtk.DrawingArea):
    """Hue by angle, saturation by radius; brightness from a separate slider."""
    SIZE = 236

    def __init__(self, on_pick):
        super().__init__()
        self.set_size_request(self.SIZE, self.SIZE)
        self.on_pick = on_pick
        self.h, self.s, self.v = 0.0, 1.0, 1.0
        self.disc = self._make_disc(self.SIZE - 28)
        self.set_draw_func(self.draw)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", lambda g, x, y: self.pick(x, y))
        drag.connect("drag-update", self._drag)
        self.add_controller(drag)
        self.t = 0.0
        self.add_tick_callback(self._tick)

    def _tick(self, _w, clock):
        self.t = clock.get_frame_time() / 1e6
        self.queue_draw()
        return True

    def _drag(self, g, dx, dy):
        ok, x, y = g.get_start_point()
        if ok:
            self.pick(x + dx, y + dy)

    @staticmethod
    def _make_disc(d):
        r = d / 2
        yy, xx = np.mgrid[0:d, 0:d].astype(np.float32) + 0.5
        dx, dy = xx - r, yy - r
        rad = np.hypot(dx, dy) / r
        hue = (np.arctan2(-dy, dx) / (2 * math.pi)) % 1.0
        sat = np.clip(rad, 0, 1)
        i = np.floor(hue * 6).astype(int) % 6
        f = hue * 6 - np.floor(hue * 6)
        p, q, t = 1 - sat, 1 - sat * f, 1 - sat * (1 - f)
        one = np.ones_like(sat)
        rgb = np.choose(i[None], [
            np.stack([one, t, p]), np.stack([q, one, p]), np.stack([p, one, t]),
            np.stack([p, q, one]), np.stack([t, p, one]), np.stack([one, p, q])])
        a = np.clip((1 - rad) * r + 0.5, 0, 1)                # anti-aliased edge
        buf = np.zeros((d, d, 4), np.uint8)                    # premultiplied BGRA
        buf[..., 0] = rgb[2] * a * 255
        buf[..., 1] = rgb[1] * a * 255
        buf[..., 2] = rgb[0] * a * 255
        buf[..., 3] = a * 255
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, d, d)
        np.ndarray((d, surf.get_stride() // 4, 4), np.uint8, surf.get_data())[:, :d] = buf
        surf.mark_dirty()
        return surf

    def set_hsv(self, h, s, v):
        self.h, self.s, self.v = h, s, v
        self.queue_draw()

    def pick(self, x, y):
        c = self.SIZE / 2
        r = (self.SIZE - 28) / 2
        dx, dy = x - c, y - c
        self.h = (math.atan2(-dy, dx) / (2 * math.pi)) % 1.0
        self.s = min(1.0, math.hypot(dx, dy) / r)
        self.queue_draw()
        self.on_pick(self.h, self.s, self.v)

    def draw(self, _a, cr, w, h):
        c = self.SIZE / 2
        r = (self.SIZE - 28) / 2
        cr.set_line_width(1)
        # rotating HUD ring with ticks
        cr.set_source_rgba(0, 0.9, 1, 0.25)
        cr.arc(c, c, r + 9, 0, 2 * math.pi)
        cr.stroke()
        for k in range(60):
            a = k * math.pi / 30 + self.t * 0.15
            l = 5 if k % 5 == 0 else 2
            cr.set_source_rgba(0, 0.9, 1, 0.55 if k % 5 == 0 else 0.25)
            cr.move_to(c + math.cos(a) * (r + 9), c + math.sin(a) * (r + 9))
            cr.line_to(c + math.cos(a) * (r + 9 + l), c + math.sin(a) * (r + 9 + l))
            cr.stroke()
        # disc, darkened by brightness
        cr.set_source_surface(self.disc, c - r, c - r)
        cr.paint()
        cr.arc(c, c, r, 0, 2 * math.pi)
        cr.set_source_rgba(0, 0, 0, 1 - self.v)
        cr.fill()
        # marker
        a = self.h * 2 * math.pi
        mx, my = c + math.cos(a) * self.s * r, c - math.sin(a) * self.s * r
        pr, pg, pb = colorsys.hsv_to_rgb(self.h, self.s, self.v)
        cr.set_source_rgb(pr, pg, pb)
        cr.arc(mx, my, 8, 0, 2 * math.pi)
        cr.fill_preserve()
        cr.set_line_width(2)
        cr.set_source_rgb(1, 1, 1)
        cr.stroke()
        cr.set_source_rgba(1, 1, 1, 0.5)
        cr.set_line_width(1)
        for ang in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
            cr.move_to(mx + math.cos(ang) * 11, my + math.sin(ang) * 11)
            cr.line_to(mx + math.cos(ang) * 16, my + math.sin(ang) * 16)
        cr.stroke()


# ---------------------------------------------------------------- HUD frame
class Frame(Gtk.DrawingArea):
    """Corner brackets, scan lines and a glow line behind the content."""

    def __init__(self):
        super().__init__()
        self.set_draw_func(self.draw)
        self.set_can_target(False)

    def draw(self, _a, cr, w, h):
        cr.set_source_rgba(0, 0.9, 1, 0.025)
        for y in range(0, h, 3):
            cr.rectangle(0, y, w, 1)
        cr.fill()
        cr.set_source_rgba(0, 0.9, 1, 0.8)
        cr.set_line_width(2)
        L, m = 22, 6
        for x, y, sx, sy in ((m, m, 1, 1), (w - m, m, -1, 1), (m, h - m, 1, -1),
                             (w - m, h - m, -1, -1)):
            cr.move_to(x, y + sy * L)
            cr.line_to(x, y)
            cr.line_to(x + sx * L, y)
        cr.stroke()
        cr.set_source_rgba(0, 0.9, 1, 0.25)
        cr.set_line_width(1)
        cr.move_to(18, 66.5)
        cr.line_to(w - 18, 66.5)
        cr.stroke()


class Swatch(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.set_size_request(26, 26)
        self.color = "#000000"
        self.set_draw_func(self.draw)

    def set(self, hex_):
        self.color = hex_
        self.queue_draw()

    def draw(self, _a, cr, w, h):
        r, g, b = (c / 255 for c in eye_config.hex_rgb(self.color))
        cr.set_source_rgba(r, g, b, 0.25)
        cr.rectangle(0, 0, w, h)
        cr.fill()
        cr.set_source_rgb(r, g, b)
        cr.rectangle(4, 4, w - 8, h - 8)
        cr.fill()


# ---------------------------------------------------------------- window
class Settings(Gtk.ApplicationWindow):
    def __init__(self, app):
        cfg = eye_config.load()
        T = self.T = eye_config.TEXT.get(cfg["lang"], eye_config.TEXT["ru"])
        super().__init__(application=app, title=T["title"])
        self.add_css_class("hud")
        self.set_default_size(W, H)
        self.set_resizable(False)
        self.set_decorated(False)          # HUD look, Esc closes
        self.cfg = eye_config.load()
        self.target = "both" if self.cfg["color"] == self.cfg["small_color"] else "color"
        self.part = "eye"               # what the wheel paints: "eye" (veins, lids) or "iris"
        self._save_pending = False

        overlay = Gtk.Overlay()
        overlay.set_child(Frame())
        self.set_child(overlay)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for side in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{side}")(20)
        overlay.add_overlay(root)

        # header
        head = Gtk.Box(spacing=12)
        tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        t = Gtk.Label(label="◉ EYE // CONTROL", xalign=0)
        t.add_css_class("hud-title")
        tbox.append(t)
        sub = Gtk.Label(label="ASCII WALLPAPER · LIVE", xalign=0)
        sub.add_css_class("hud-sub")
        tbox.append(sub)
        head.append(tbox)
        self.lbtn = {}
        for code in ("ru", "en"):                      # interface language
            b = Gtk.Button(label=code.upper(), valign=Gtk.Align.CENTER)
            b.add_css_class("hud-btn")
            if code == self.cfg["lang"]:
                b.add_css_class("on")
            b.connect("clicked", lambda _b, c=code: self.set_lang(c))
            head.append(b)
            self.lbtn[code] = b
        lab = Gtk.Label(label=T["on"], margin_start=8)
        lab.add_css_class("hud-label")
        head.append(lab)
        self.on_sw = Gtk.Switch(active=running() and self.cfg["enabled"], valign=Gtk.Align.CENTER)
        self.on_sw.connect("notify::active", lambda s, _p: self.on_enabled(s.get_active()))
        head.append(self.on_sw)
        root.append(head)

        # eye style (applies to the target chosen on the right: big / small / all)
        lab = Gtk.Label(label=T["style"], xalign=0, margin_top=4)
        lab.add_css_class("hud-label")
        root.append(lab)
        grid = Gtk.Grid(column_spacing=6, row_spacing=6, column_homogeneous=True)
        self.stbtn = {}
        for i, (sid, text) in enumerate(zip(eye_config.STYLE_IDS, T["styles"])):
            b = Gtk.Button(label=text, hexpand=True)
            b.add_css_class("hud-btn")
            b.connect("clicked", lambda _b, s=sid: self.set_style(s))
            grid.attach(b, i % 5, i // 5, 1, 1)
            self.stbtn[sid] = b
        root.append(grid)

        body = Gtk.Box(spacing=22, margin_top=6)
        root.append(body)

        # left: wheel + brightness
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.wheel = Wheel(self.on_wheel)
        left.append(self.wheel)
        vrow = Gtk.Box(spacing=8)
        vl = Gtk.Label(label=T["bright"])
        vl.add_css_class("hud-label")
        vrow.append(vl)
        self.vscale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.15, 1.0, 0.01)
        self.vscale.set_draw_value(False)
        self.vscale.set_hexpand(True)
        self.vscale.connect("value-changed", self.on_value)
        vrow.append(self.vscale)
        left.append(vrow)
        body.append(left)

        # right: targets, values, count, bar, buttons
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True)
        body.append(right)
        lab = Gtk.Label(label=T["for"], xalign=0)
        lab.add_css_class("hud-label")
        right.append(lab)
        seg = Gtk.Box(spacing=6, homogeneous=True)
        self.tbtn = {}
        for key, text in (("color", T["big"]), ("small_color", T["small"]), ("both", T["all"])):
            b = Gtk.Button(label=text)
            b.add_css_class("hud-btn")
            b.add_css_class("target")
            b.connect("clicked", lambda _b, k=key: self.set_target(k))
            seg.append(b)
            self.tbtn[key] = b
        right.append(seg)

        seg = Gtk.Box(spacing=6)
        self.pbtn = {}
        for key, text in (("eye", T["eye"]), ("iris", T["iris"])):
            b = Gtk.Button(label=text, hexpand=True)
            b.add_css_class("hud-btn")
            b.connect("clicked", lambda _b, k=key: self.set_part(k))
            seg.append(b)
            self.pbtn[key] = b
        same = Gtk.Button(label="=", tooltip_text=T["same"])
        same.add_css_class("hud-btn")
        same.connect("clicked", self.on_iris_same)
        seg.append(same)
        right.append(seg)

        self.sw = {}
        self.hexl = {}
        for key, ikey, text in (("color", "iris", T["big"]), ("small_color", "small_iris", T["small"])):
            row = Gtk.Box(spacing=8)
            for k in (key, ikey):
                self.sw[k] = Swatch()
                row.append(self.sw[k])
            l = Gtk.Label(label=text, xalign=0, hexpand=True)
            l.add_css_class("hud-label")
            row.append(l)
            hx = Gtk.Label(label="")
            hx.add_css_class("hud-hex")
            row.append(hx)
            right.append(row)
            self.hexl[key] = hx

        row = Gtk.Box(spacing=8, margin_top=4)
        l = Gtk.Label(label=T["count"], xalign=0)
        l.add_css_class("hud-label")
        row.append(l)
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 24, 1)
        sc.set_value(self.cfg["extra"])
        self.count_sc = sc
        sc.set_tooltip_text(T["count_tip"])
        l.set_tooltip_text(T["count_tip"])
        sc.set_digits(0)
        sc.set_draw_value(True)
        sc.set_value_pos(Gtk.PositionType.RIGHT)
        sc.set_hexpand(True)
        sc.connect("value-changed", lambda s: self.update(extra=int(round(s.get_value()))))
        row.append(sc)
        right.append(row)

        row = Gtk.Box(spacing=8)
        l = Gtk.Label(label=T["bar"], xalign=0, hexpand=True)
        l.add_css_class("hud-label")
        row.append(l)
        bar = Gtk.Switch(active=self.cfg["bar"], valign=Gtk.Align.CENTER)
        bar.connect("notify::active", lambda s, _p: self.update(bar=s.get_active()))
        row.append(bar)
        right.append(row)

        btns = Gtk.Box(spacing=6, homogeneous=True, valign=Gtk.Align.END, vexpand=True)
        for text, cb in ((T["wall"], self.on_wallpaper), (T["reset"], self.on_reset)):
            b = Gtk.Button(label=text)
            b.add_css_class("hud-btn")
            b.connect("clicked", cb)
            btns.append(b)
        right.append(btns)

        esc = Gtk.EventControllerKey()
        esc.connect("key-pressed", lambda _c, k, *_: k == Gdk.KEY_Escape and self.close())
        self.add_controller(esc)

        self.set_target(self.target)
        self.refresh()

    # ---------------------------------------------------------------- state
    def keys(self):
        base = ("color", "small_color") if self.target == "both" else (self.target,)
        if self.part == "iris":
            return tuple({"color": "iris", "small_color": "small_iris"}[k] for k in base)
        return base

    def value(self, k):
        """Effective colour of a key (an empty iris colour follows the eye colour)."""
        base = {"iris": "color", "small_iris": "small_color"}.get(k)
        return self.cfg[k] or (self.cfg[base] if base else "#000000")

    def set_part(self, part):
        self.part = part
        for k, b in self.pbtn.items():
            (b.add_css_class if k == part else b.remove_css_class)("on")
        self.set_target(self.target)

    def on_iris_same(self, *_):
        base = ("color", "small_color") if self.target == "both" else (self.target,)
        for k in base:
            self.cfg[{"color": "iris", "small_color": "small_iris"}[k]] = ""
        self.refresh()
        self.set_target(self.target)
        self.save_soon()

    def set_target(self, key):
        self.target = key
        for k, b in self.tbtn.items():
            (b.add_css_class if k == key else b.remove_css_class)("on")
        self.mark_style()
        for k, b in self.pbtn.items():
            (b.add_css_class if k == self.part else b.remove_css_class)("on")
        h, s, v = hex_hsv(self.value(self.keys()[0]))
        self.wheel.set_hsv(h, s, v)
        self.vscale.handler_block_by_func(self.on_value)
        self.vscale.set_value(max(0.15, v))
        self.vscale.handler_unblock_by_func(self.on_value)

    def style_keys(self):
        return {"color": ("style",), "small_color": ("small_style",),
                "both": ("style", "small_style")}[self.target]

    def set_style(self, sid):
        if sid == "alucard":                    # preset: style + colours + count
            self.cfg.update(eye_config.ALUCARD)
            self.count_sc.set_value(self.cfg["extra"])
            self.refresh()
            self.set_target(self.target)
            self.save_soon()
            return
        keys = self.style_keys()
        if sid == "mix":                        # only small eyes can mix
            keys = ("small_style",)
        for k in keys:
            self.cfg[k] = sid
        self.mark_style()
        self.save_soon()

    def mark_style(self):
        cur = {self.cfg[k] for k in self.style_keys()}
        for sid, b in self.stbtn.items():
            (b.add_css_class if sid in cur else b.remove_css_class)("on")

    def refresh(self):
        for k, ik in (("color", "iris"), ("small_color", "small_iris")):
            self.sw[k].set(self.value(k))
            self.sw[ik].set(self.value(ik))
            self.hexl[k].set_label(self.value(k).upper() + (" / " + self.cfg[ik].upper() if self.cfg[ik] else ""))

    def on_wheel(self, h, s, v):
        self.apply_color(hsv_hex(h, s, v))

    def on_value(self, sc):
        self.wheel.v = sc.get_value()
        self.wheel.queue_draw()
        self.apply_color(hsv_hex(self.wheel.h, self.wheel.s, self.wheel.v))

    def apply_color(self, hex_):
        for k in self.keys():
            self.cfg[k] = hex_
        self.refresh()
        self.save_soon()

    def update(self, **kw):
        self.cfg.update(kw)
        self.save_soon()

    def save_soon(self):
        """Dragging on the wheel changes colour every frame; write at most ~8×/s."""
        if not self._save_pending:
            self._save_pending = True
            GLib.timeout_add(120, self._save)

    def _save(self):
        self._save_pending = False
        eye_config.save(self.cfg)
        return False

    # ---------------------------------------------------------------- actions
    def on_enabled(self, on):
        self.cfg["enabled"] = on
        self._save()            # now, not delayed: `--start` reads "enabled" from the file
        if on:
            subprocess.Popen([LAUNCHER, "--start"], start_new_session=True)
        else:
            subprocess.run([LAUNCHER, "--stop"])

    def on_wallpaper(self, *_):
        cmd = os.path.expanduser(WALLPAPER_PICKER)
        if shutil.which(cmd.split()[0]):
            subprocess.Popen(["sh", "-c", cmd], start_new_session=True)
            self.close()

    def set_lang(self, code):
        if code == self.cfg["lang"]:
            return
        self.cfg["lang"] = code
        self._save()
        self.reopen()

    def reopen(self):
        """Rebuild the window (new language / defaults) in place."""
        Settings(self.get_application()).present()
        self.close()

    def on_reset(self, *_):
        d = eye_config.DEFAULTS
        self.cfg.update(color=d["color"], small_color=d["small_color"],
                        style=d["style"], small_style=d["small_style"],
                        iris=d["iris"], small_iris=d["small_iris"],
                        extra=d["extra"], bar=d["bar"])
        eye_config.save(self.cfg)
        self.reopen()


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="local.eyewallpaper.settings")

    def do_activate(self):
        win = self.get_active_window()
        if win is None:
            prov = Gtk.CssProvider()
            prov.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            win = Settings(self)
        win.present()


if __name__ == "__main__":
    App().run(None)
