#!/usr/bin/env python3
"""Settings window for the ASCII eye wallpaper: on/off, colours, number of eyes.
Changes are saved to the config file and the running wallpaper picks them up live."""
import os
import subprocess
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import eye_config  # noqa: E402

LAUNCHER = os.path.join(DIR, "eye-wallpaper")

CSS = """
window { background: #0d0b0c; color: #e8e2e2; }
.title { font-size: 20px; font-weight: 800; letter-spacing: 2px; }
.section { font-weight: 700; color: #b8a8a8; margin-top: 8px; }
.swatch { min-width: 30px; min-height: 30px; border-radius: 15px; padding: 0;
          border: 2px solid transparent; }
.swatch.active { border-color: #ffffff; }
"""


def rgba(hex_):
    c = Gdk.RGBA()
    c.parse(hex_)
    return c


def to_hex(c):
    return "#%02x%02x%02x" % (round(c.red * 255), round(c.green * 255), round(c.blue * 255))


def running():
    return subprocess.run(["pgrep", "-f", "^python3 .*eye_linux.py"],
                          stdout=subprocess.DEVNULL).returncode == 0


class Settings(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Глаза — настройки")
        self.set_default_size(460, -1)
        self.cfg = eye_config.load()
        self.swatches = {}          # key -> [(button, hex)]
        self.pickers = {}

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(18)
        self.set_child(box)

        t = Gtk.Label(label="👁  ГЛАЗА", xalign=0)
        t.add_css_class("title")
        box.append(t)

        self.on_sw = self.switch_row(box, "Глаза на обоях", running() and self.cfg["enabled"],
                                     self.on_enabled)
        self.color_section(box, "Цвет большого глаза", "color")
        self.color_section(box, "Цвет маленьких глаз", "small_color")

        same = Gtk.Button(label="Маленьким — тот же цвет, что у большого")
        same.connect("clicked", lambda *_: self.set_color("small_color", self.cfg["color"]))
        box.append(same)

        row = Gtk.Box(spacing=10)
        lab = Gtk.Label(label="Маленьких глаз", xalign=0, hexpand=True)
        lab.add_css_class("section")
        row.append(lab)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 8, 1)
        scale.set_value(self.cfg["extra"])
        scale.set_digits(0)
        scale.set_draw_value(True)
        scale.set_size_request(220, -1)
        scale.connect("value-changed", lambda s: self.update(extra=int(round(s.get_value()))))
        row.append(scale)
        box.append(row)

        self.switch_row(box, "Глаза в верхней панели", self.cfg["bar"],
                        lambda v: self.update(bar=v))

        reset = Gtk.Button(label="Сбросить")
        reset.connect("clicked", self.on_reset)
        box.append(reset)

    # ---------------------------------------------------------------- widgets
    def switch_row(self, box, text, active, cb):
        row = Gtk.Box(spacing=10)
        lab = Gtk.Label(label=text, xalign=0, hexpand=True)
        lab.add_css_class("section")
        row.append(lab)
        sw = Gtk.Switch(active=active, valign=Gtk.Align.CENTER)
        sw.connect("notify::active", lambda s, _p: cb(s.get_active()))
        row.append(sw)
        box.append(row)
        return sw

    def color_section(self, box, text, key):
        row = Gtk.Box(spacing=10)
        lab = Gtk.Label(label=text, xalign=0, hexpand=True)
        lab.add_css_class("section")
        row.append(lab)
        picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
        picker.set_rgba(rgba(self.cfg[key]))
        picker.connect("notify::rgba", lambda b, _p: self.set_color(key, to_hex(b.get_rgba())))
        row.append(picker)
        box.append(row)
        self.pickers[key] = picker

        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=10,
                           min_children_per_line=5, column_spacing=6, row_spacing=6)
        self.swatches[key] = []
        for name, hex_ in eye_config.PRESETS:
            b = Gtk.Button(tooltip_text=name)
            b.add_css_class("swatch")
            prov = Gtk.CssProvider()
            prov.load_from_string(f"button {{ background: {hex_}; }}")
            b.get_style_context().add_provider(prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
            b.connect("clicked", lambda _b, h=hex_: self.set_color(key, h))
            flow.append(b)
            self.swatches[key].append((b, hex_))
        box.append(flow)
        self.mark(key)

    def mark(self, key):
        for b, h in self.swatches[key]:
            (b.add_css_class if h.lower() == self.cfg[key].lower() else b.remove_css_class)("active")

    # ---------------------------------------------------------------- actions
    def update(self, **kw):
        self.cfg.update(kw)
        eye_config.save(self.cfg)

    def set_color(self, key, hex_):
        if self.cfg[key].lower() == hex_.lower():
            return
        self.update(**{key: hex_})
        self.mark(key)
        if to_hex(self.pickers[key].get_rgba()) != hex_.lower():
            self.pickers[key].set_rgba(rgba(hex_))

    def on_enabled(self, on):
        self.update(enabled=on)
        if on:
            subprocess.Popen([LAUNCHER, "--start"], start_new_session=True)
        else:
            subprocess.run([LAUNCHER, "--stop"])

    def on_reset(self, *_):
        d = eye_config.DEFAULTS
        for k in ("color", "small_color"):
            self.set_color(k, d[k])
        self.update(extra=d["extra"], bar=d["bar"])
        Settings(self.get_application()).present()
        self.close()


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
