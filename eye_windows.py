#!/usr/bin/env python3
"""Crimson ASCII eye — live wallpaper for Windows 10/11 (front-end).

Draws one eye per monitor into a borderless window that is re-parented into
the desktop's WorkerW layer, i.e. behind the desktop icons (the same trick
Wallpaper Engine / Lively use). The eyes follow the cursor, blink, dilate
and glitch.

    pythonw eye_windows.py            # run as wallpaper (no console)
    python  eye_windows.py --window   # debug: ordinary window, any OS
    pythonw eye_windows.py --stop     # stop it and restore the normal wallpaper
"""
import argparse
import atexit
import ctypes
import os
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eye_core import CH, CHARS, CW, Eye, EyeState, Gaze, eye_dirty  # noqa: E402

TARGET_FPS = 30
STATE_HZ = 60
TITLE = "ASCII Eye Wallpaper"
PID_FILE = os.path.join(tempfile.gettempdir(), "ascii-eye-wallpaper.pid")
IS_WIN = sys.platform == "win32"


# ---------------------------------------------------------------- Win32
if IS_WIN:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR,
                                     wintypes.LPCWSTR]
    user32.SetParent.restype = wintypes.HWND
    user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                           wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
                                           ctypes.POINTER(ctypes.c_size_t)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def set_dpi_aware():
    """Work in physical pixels so window, monitors and cursor agree."""
    if not IS_WIN:
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # per-monitor v2
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            user32.SetProcessDPIAware()


def virtual_screen():
    """(x, y, w, h) of the whole desktop spanning all monitors."""
    sm = user32.GetSystemMetrics
    return sm(76), sm(77), sm(78), sm(79)


def monitors():
    """List of (x, y, w, h) monitor rectangles in virtual-screen coords."""
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def cb(hmon, _hdc, _rect, _data):
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        r = mi.rcMonitor
        out.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return 1

    user32.EnumDisplayMonitors(None, None, cb, 0)
    return sorted(out)


def cursor_pos():
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return float(pt.x), float(pt.y)
    return None


def find_workerw():
    """Ask Explorer to create the WorkerW layer behind the icons and return it."""
    progman = user32.FindWindowW("Progman", None)
    res = ctypes.c_size_t()
    for wp, lp in ((0xD, 0x1), (0, 0)):
        user32.SendMessageTimeoutW(progman, 0x052C, wp, lp, 0, 1000, ctypes.byref(res))

    # Windows 11 24H2+: the WorkerW is a child of Progman
    w = user32.FindWindowExW(progman, None, "WorkerW", None)
    if w:
        return w

    # older builds: the WorkerW right after the top-level window that hosts the icons
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum(top, _lp):
        if user32.FindWindowExW(top, None, "SHELLDLL_DefView", None):
            ww = user32.FindWindowExW(None, top, "WorkerW", None)
            if ww:
                found.append(ww)
        return True

    user32.EnumWindows(enum, 0)
    return found[0] if found else progman


def refresh_wallpaper():
    """Repaint the normal wallpaper (clears our last frame from the desktop)."""
    buf = ctypes.create_unicode_buffer(520)
    user32.SystemParametersInfoW(0x0073, len(buf), buf, 0)          # SPI_GETDESKWALLPAPER
    user32.SystemParametersInfoW(0x0014, 0, buf, 0x02)              # SPI_SETDESKWALLPAPER


# ---------------------------------------------------------------- drawing
def build_atlas(pygame):
    """Glyph alpha masks sorted by ink coverage: shape (n, CH, CW)."""
    font = pygame.font.SysFont("consolas,dejavusansmono,couriernew,monospace", 13, bold=True)
    glyphs = []
    for ch in dict.fromkeys(CHARS):
        surf = pygame.Surface((CW, CH), pygame.SRCALPHA)
        g = font.render(ch, True, (255, 255, 255))
        surf.blit(g, ((CW - g.get_width()) // 2, (CH - g.get_height()) // 2))
        a = pygame.surfarray.array_alpha(surf).T.copy()          # (CH, CW)
        glyphs.append(a)
    glyphs.sort(key=lambda a: int(a.sum()))
    return np.stack(glyphs)


class MonitorEye:
    def __init__(self, pygame, rect, origin, seed, atlas):
        self.pg = pygame
        self.x, self.y, self.w, self.h = rect
        self.ox, self.oy = self.x - origin[0], self.y - origin[1]   # position in our window
        self.cols, self.rows = self.w // CW, self.h // CH
        self.atlas = atlas
        self.eye = Eye(self.cols, self.rows, seed, atlas.shape[0])
        self.gaze = Gaze()
        self.key = None
        gray = [(i, i, i) for i in range(256)]
        self.mask_pal = gray
        self.mw, self.mh = self.cols * CW, self.rows * CH
        self.offx = self.ox + (self.w - self.mw) // 2
        self.offy = self.oy + (self.h - self.mh) // 2

    def step(self, st, dt):
        self.gaze.update(self.gaze.look_for(st, self.x, self.y, self.w, self.h), self.x + self.w / 2, self.y + self.h / 2, self.h, dt)
        dirty, self.key = eye_dirty(self.eye, st, self.gaze, self.key)
        return dirty

    def draw(self, screen, st):
        pg = self.pg
        idx, packed = self.eye.render(self.gaze.yaw, self.gaze.pitch, st.open, st.pupil,
                                      st.now, st.agitation)
        # per-cell colours -> tiny RGB surface, scaled up with nearest neighbour
        rgb = np.empty((self.rows, self.cols, 3), np.uint8)
        rgb[..., 0] = (packed >> 16) & 255
        rgb[..., 1] = (packed >> 8) & 255
        rgb[..., 2] = packed & 255
        small = pg.image.frombuffer(rgb.tobytes(), (self.cols, self.rows), "RGB")
        big = pg.transform.scale(small, (self.mw, self.mh))
        # glyph coverage as an 8-bit greyscale image, multiplied onto the colours
        mask = np.empty((self.mh, self.mw), np.uint8)
        mask.reshape(self.rows, CH, self.cols, CW)[...] = self.atlas[idx].transpose(0, 2, 1, 3)
        msurf = pg.image.frombuffer(mask.tobytes(), (self.mw, self.mh), "P")
        msurf.set_palette(self.mask_pal)
        big.blit(msurf, (0, 0), special_flags=pg.BLEND_RGB_MULT)
        screen.fill((0, 0, 0), (self.ox, self.oy, self.w, self.h))
        screen.blit(big, (self.offx, self.offy))
        return pg.Rect(self.ox, self.oy, self.w, self.h)


def stop():
    """Kill the running instance (by PID file) and repaint the normal wallpaper."""
    try:
        with open(PID_FILE) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        print("not running")
        return
    if IS_WIN:
        h = ctypes.windll.kernel32.OpenProcess(0x0001, False, pid)      # PROCESS_TERMINATE
        if h:
            ctypes.windll.kernel32.TerminateProcess(h, 0)
            ctypes.windll.kernel32.CloseHandle(h)
        refresh_wallpaper()
    try:
        os.remove(PID_FILE)
    except OSError:
        pass


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--window", action="store_true",
                    help="debug: ordinary 1280x720 window instead of the wallpaper layer")
    ap.add_argument("--stop", action="store_true", help="stop a running wallpaper")
    args = ap.parse_args()
    if args.stop:
        stop()
        return
    as_wallpaper = IS_WIN and not args.window

    set_dpi_aware()
    if as_wallpaper:
        vx, vy, vw, vh = virtual_screen()
        os.environ["SDL_VIDEO_WINDOW_POS"] = f"{vx},{vy}"
    import pygame                                              # after the env var is set

    pygame.init()
    pygame.display.set_caption(TITLE)
    if as_wallpaper:
        screen = pygame.display.set_mode((vw, vh), pygame.NOFRAME)
        hwnd = pygame.display.get_wm_info()["window"]
        user32.SetParent(hwnd, find_workerw())
        user32.SetWindowPos(hwnd, None, 0, 0, vw, vh, 0x0010 | 0x0004)   # NOACTIVATE|NOZORDER
        mons, origin = monitors(), (vx, vy)
        atexit.register(refresh_wallpaper)
        with open(PID_FILE, "w") as f:
            f.write(str(os.getpid()))
        atexit.register(lambda: os.path.exists(PID_FILE) and os.remove(PID_FILE))
    else:
        screen = pygame.display.set_mode((1280, 720))
        mons, origin = [(0, 0, 1280, 720)], (0, 0)

    atlas = build_atlas(pygame)
    eyes = [MonitorEye(pygame, r, origin, 1337 + i, atlas) for i, r in enumerate(mons)]
    st = EyeState()
    clock = pygame.time.Clock()
    screen.fill((0, 0, 0))
    pygame.display.flip()
    next_state = time.monotonic()
    last = time.monotonic()

    while True:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE
                                          and not as_wallpaper):
                pygame.quit()
                return
        now = time.monotonic()
        while next_state <= now:                                # state at STATE_HZ
            if as_wallpaper:
                p = cursor_pos()
            else:
                mx, my = pygame.mouse.get_pos()
                p = (float(mx), float(my))
            st.update(next_state, p)
            next_state += 1 / STATE_HZ
        dt, last = min(0.2, now - last), now
        dirty = [e.draw(screen, st) for e in eyes if e.step(st, dt)]
        if dirty:
            pygame.display.update(dirty)
        clock.tick(TARGET_FPS)


if __name__ == "__main__":
    main()
