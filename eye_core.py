"""Platform-independent core of the ASCII eye wallpaper.

The eye is computed on a grid of glyph cells (numpy): each frame gives
`idx` (glyph index per cell, glyphs sorted by ink coverage) and `packed`
(0xRRGGBB colour per cell). Front-ends turn that into pixels with a glyph
atlas of shape (n, CH, CW) and draw it however their platform likes.
"""
import math
import time
from collections import OrderedDict

import numpy as np

CW, CH = 8, 14          # glyph cell, px
SHIMMER_HZ = 10         # ink flicker rate (steady, also when the eye is still)
CHARS = " .`'-:,;~_^=+!*/\\|()<>il1tfjrxnuvczXYUJCLQ0OZmwqpdbkhao#MW&8%B@$"

R = 1.35                # eyeball radius (units: half screen height = 1)
IRIS = 0.40             # iris angular radius, rad
PUPIL = 0.15            # pupil angular radius, rad (scaled by dilation)
NB = 160                # iris fiber count
DEFAULT_COLOR = (205, 22, 42)   # crimson accent
# eye styles: iris angular radius per style (bigger = less white visible)
STYLES = ("human", "cat", "reptile", "demon", "machine", "vampire", "shadow", "alucard")
STYLE_IRIS = {"human": 0.40, "cat": 0.60, "reptile": 0.56, "demon": 0.46,
              "machine": 0.42, "vampire": 0.40, "shadow": 0.44,
              "alucard": 0.46}
LIGHT = np.array([-0.35, -0.45, 0.82]) / np.linalg.norm([-0.35, -0.45, 0.82])


# shading cache shared by all quantised eyes (the small ones): a small eye's
# look is a handful of poses, so after a few seconds nearly every frame is a hit
_SHADE_CACHE = OrderedDict()
SHADE_CACHE_MAX = 2500


# ---------------------------------------------------------------- helpers
def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def value_noise(h, w, cell, rng):
    g = rng.random((h // cell + 2, w // cell + 2)).astype(np.float32)
    ys, xs = np.arange(h) / cell, np.arange(w) / cell
    y0, x0 = ys.astype(int), xs.astype(int)
    fy, fx = ys - y0, xs - x0
    fy, fx = (fy * fy * (3 - 2 * fy))[:, None], fx * fx * (3 - 2 * fx)
    a, b = g[y0][:, x0], g[y0][:, x0 + 1]
    c, d = g[y0 + 1][:, x0], g[y0 + 1][:, x0 + 1]
    top, bot = a + (b - a) * fx, c + (d - c) * fx
    return top + (bot - top) * fy


def fbm(h, w, rng, cells=(16, 8, 4, 2)):
    tot, amp, s = 0.0, 1.0, 0.0
    for c in cells:
        tot = tot + amp * value_noise(h, w, c, rng)
        s += amp
        amp *= 0.5
    return tot / s


# ---------------------------------------------------------------- the eye
class Eye:
    def __init__(self, cols, rows, seed, nchar, scale=1.0, quant=0.0, tex_seed=None):
        self.nchar = nchar
        # quant > 0: snap the pose and share cached shading between eyes with the
        # same tex_seed (same textures); seed still drives shimmer and glitches
        self.quant = quant
        self.seed = seed if tex_seed is None else tex_seed
        rng = np.random.default_rng(self.seed)
        self.rng = np.random.default_rng(seed)
        self.cols, self.rows = cols, rows
        self.scale = scale
        s = rows * CH / 2 * scale               # px per unit (scale < 1: smaller eye)
        xs = ((np.arange(cols) + 0.5) * CW - cols * CW / 2) / s
        ys = ((np.arange(rows) + 0.5) * CH - rows * CH / 2) / s
        X, Y = np.meshgrid(xs.astype(np.float32), ys.astype(np.float32))
        self.X, self.Y = X, Y
        self.dy = CH / s                        # one row in Y units (coarse on small eyes)
        self.W = min(1.6, float(xs.max()) * 0.9)  # half width of the eye opening
        t = np.clip(np.abs(X) / self.W, 0, 1)
        self.t = t
        self.base = (1 - t * t) ** 0.8          # lid curve profile, 0 at corners

        # eyeball sphere (static part)
        r2 = X * X + Y * Y
        self.ball = r2 < R * R
        z = np.sqrt(np.maximum(R * R - r2, 0))
        self.n = np.stack([X / R, Y / R, z / R])
        lam = np.clip(np.tensordot(LIGHT, self.n, 1), 0, 1)
        self.scl_shade = 0.55 + 0.45 * lam

        # static textures
        v = 1 - np.abs(2 * fbm(rows, cols, rng, (12, 6, 3)) - 1)
        v2 = 1 - np.abs(2 * fbm(rows, cols, rng, (7, 3, 2)) - 1)
        edge = smoothstep(0.30, 1.05, np.sqrt(r2) / R)
        self.veins = np.maximum(smoothstep(0.86, 0.97, v), 0.6 * smoothstep(0.9, 0.98, v2)) * edge
        self.skin = fbm(rows, cols, rng, (10, 5, 2, 1))
        self.speck = rng.random((rows, cols)).astype(np.float32)
        ell = np.sqrt((X / (self.W * 1.15)) ** 2 + (Y / 1.0) ** 2)
        self.vignette = smoothstep(1.35, 0.55, ell)

        f = rng.random(NB)
        f = np.convolve(np.concatenate([f[-2:], f, f[:2]]), np.ones(3) / 3, "same")[2:-2]
        self.fibers = ((f - f.min()) / (f.max() - f.min())) ** 1.6
        self.crypts = rng.random(NB) > 0.85

        self.style = "human"
        self.iris_rgb = None                    # None: iris follows the accent colour
        self.set_color(DEFAULT_COLOR)
        self.glitch_until = 0.0
        self.next_glitch = time.monotonic() + self.rng.uniform(1, 5)
        self.bands = []

    def set_color(self, rgb):
        """Accent colour (r, g, b 0-255) of veins, iris and lid rims; the rest is derived."""
        a = np.array(rgb, np.float32)
        if getattr(self, "accent", None) is not None and np.array_equal(a, self.accent):
            return
        w = np.array([255, 255, 255], np.float32)
        self.accent = a
        self.pink = a * 0.6 + np.array([200, 200, 200], np.float32) * 0.4
        self.hot = a * 0.5 + w * 0.5
        self.rimc = a * 0.75 + w * 0.25
        self._iris_derive()
        self._key = None                                  # re-shade

    def set_iris_color(self, rgb):
        """Separate iris colour (r, g, b), or None to follow the accent colour."""
        rgb = None if rgb is None else tuple(int(c) for c in rgb)
        if rgb == self.iris_rgb:
            return
        self.iris_rgb = rgb
        self._iris_derive()
        self._key = None

    def _iris_derive(self):
        a = self.accent if self.iris_rgb is None else np.array(self.iris_rgb, np.float32)
        self.iris_a = a
        self.iris_hot = a * 0.5 + np.array([255, 255, 255], np.float32) * 0.5

    def set_style(self, style):
        style = style if style in STYLES else "human"
        if style != self.style:
            self.style = style
            self._key = None

    # --------------------------------------------------------------
    def render(self, yaw, pitch, open_, pupil, now, agitation, shimmer=True):
        q = self.quant
        if q:
            yaw, pitch = round(yaw / q) * q, round(pitch / q) * q
            open_, pupil = round(open_ * 20) / 20, round(pupil * 20) / 20
        key = (round(yaw, 5), round(pitch, 5), round(open_, 4), round(pupil, 4))
        if key != getattr(self, "_key", None):         # heavy part only when the eye moves
            self._key = key
            if q:
                ck = (self.cols, self.rows, self.seed, self.scale, self.style,
                      tuple(self.accent.tolist()), self.iris_rgb) + key
                hit = _SHADE_CACHE.get(ck)
                if hit is None:
                    hit = _SHADE_CACHE[ck] = self._shade(yaw, pitch, open_, pupil)
                    if len(_SHADE_CACHE) > SHADE_CACHE_MAX:
                        _SHADE_CACHE.popitem(last=False)
                else:
                    _SHADE_CACHE.move_to_end(ck)
                self._lum, self._col = hit
            else:
                self._lum, self._col = self._shade(yaw, pitch, open_, pupil)
        lum, col = self._lum, self._col

        # ink shimmer: steady SHIMMER_HZ regardless of motion
        if now - getattr(self, "_noise_t", -1.0) >= 1 / SHIMMER_HZ - 0.005:
            self._noise_t = now
            self._noise = (self.rng.random(lum.shape, np.float32) - 0.5) * (0.04 + 0.1 * agitation)
        lum = lum + self._noise
        nchar = self.nchar
        idx = (np.clip(lum, 0, 1) * (nchar - 1) + 0.5).astype(np.intp)
        col = col * (0.70 + 0.30 * np.clip(lum, 0, 1))[..., None]
        col = np.clip(col, 0, 255).astype(np.uint32)

        idx, col = self._glitch(idx, col, now, agitation)
        packed = (col[..., 0] << 16) | (col[..., 1] << 8) | col[..., 2]
        return idx, packed

    def _shade(self, yaw, pitch, open_, pupil):
        X, Y, t, base, n = self.X, self.Y, self.t, self.base, self.n

        # lids
        yt_open = -0.68 * base - 0.05 * X / self.W + 0.04 + 0.22 * pitch * base
        yb = 0.50 * base - 0.03 * X / self.W + 0.04 + 0.08 * pitch * base
        close = 0.30 * base + 0.04
        yt = close + (yt_open - close) * open_
        inside = (Y > yt) & (Y < yb) & (t < 1)

        # gaze
        g = np.array([math.sin(yaw) * math.cos(pitch), math.sin(pitch),
                      math.cos(yaw) * math.cos(pitch)], np.float32)
        c = np.tensordot(g, n, 1)
        ang = np.arccos(np.clip(c, -1, 1))
        sty = self.style
        ia = STYLE_IRIS[sty]
        ir = ang / ia
        u = np.cross(g, [0.0, 1.0, 0.0])
        u /= np.linalg.norm(u)
        v = np.cross(g, u)
        theta = np.arctan2(np.tensordot(v, n, 1), np.tensordot(u, n, 1))
        tb = ((theta / (2 * math.pi) + 0.5) * NB).astype(int) % NB

        lum = np.zeros_like(X)
        col = np.zeros(X.shape + (3,), np.float32)

        # sclera
        d_up = Y - yt
        shadow = 1 - 0.65 * min(1.0, 0.05 / self.dy) * np.exp(-np.maximum(d_up, 0) / 0.13)
        corner = smoothstep(0.72, 1.0, t)
        scl_l = 0.62 * self.scl_shade * shadow * (1 - 0.45 * corner)
        scl_l = scl_l * (1 - 0.35 * self.veins)
        white = np.array([236, 230, 228], np.float32)
        red = self.accent
        pink = self.pink
        vein_mix = np.clip(self.veins * 1.4, 0, 1)[..., None]
        scl_c = white * (1 - vein_mix) + red * vein_mix
        scl_c = scl_c * (1 - corner[..., None] * 0.6) + pink * corner[..., None] * 0.6
        if sty in ("vampire", "alucard"):                           # bloodshot
            vm = np.clip(self.veins * 3.0 + 0.15 * corner, 0, 1)[..., None]
            scl_c = white * (1 - vm) + red * vm
            scl_l = 0.55 * self.scl_shade * shadow * (1 - 0.3 * corner)
            halo = np.exp(-np.maximum(ir - 1, 0) / 0.35)[..., None]   # red glow round the iris
            scl_c = scl_c * (1 - 0.7 * halo) + self.iris_a * 0.7 * halo
            scl_l = scl_l + 0.25 * halo[..., 0] * shadow
        elif sty == "cat":
            scl_l = scl_l * 0.75
            scl_c = scl_c * 0.6 + red * 0.25 + np.array([40, 40, 10], np.float32)
        elif sty == "reptile":
            scl_l = scl_l * 0.5
            scl_c = red * 0.45 + np.array([70, 70, 40], np.float32)
        elif sty == "demon":                                        # black sclera
            scl_l = 0.10 * self.scl_shade * shadow
            scl_c = red * 0.45
        elif sty == "shadow":
            scl_l = 0.03 + 0.04 * self.veins
            scl_c = red * 0.4
        elif sty == "machine":
            scl_l = scl_l * 0.8
            scl_c = np.broadcast_to(np.array([150, 162, 178], np.float32), scl_c.shape)
        outside_ball = ~self.ball
        scl_l = np.where(outside_ball, 0.08, scl_l)

        # iris
        fib = self.fibers[tb]
        radial = 0.55 + 0.45 * np.sin(np.clip(ir, 0, 1) * math.pi)
        iris_l = 0.40 + 0.70 * fib * radial
        iris_l += 0.35 * np.exp(-((ir - 0.42) / 0.05) ** 2)           # collarette
        iris_l *= np.where(self.crypts[tb] & (ir > 0.5) & (ir < 0.85), 0.35, 1.0)
        iris_l *= 1 - 0.97 * smoothstep(0.78, 0.95, ir)               # limbal ring
        iris_l *= shadow
        pr = PUPIL * pupil / ia
        px, py = ir * np.cos(theta), ir * np.sin(theta)            # iris-plane coords
        limbal = 1 - 0.97 * smoothstep(0.78, 0.95, ir)
        if sty == "cat":
            iris_l = (0.45 + 0.6 * fib * radial + 0.35 * smoothstep(0.9, 0.2, ir)) * limbal * shadow
        elif sty == "reptile":
            iris_l = iris_l * np.where((self.speck > 0.8) & (ir > 0.3), 0.4, 1.0)
            iris_l = iris_l + 0.3 * ((tb % 9) == 0) * limbal
        elif sty == "machine":
            rings = ((ir * 6) % 1.0) < 0.16
            ticks = ((tb % 10) == 0) & (ir > 0.62)
            iris_l = (0.28 + 0.55 * rings + 0.4 * ticks) * (1 - 0.97 * smoothstep(0.88, 0.98, ir))
        elif sty in ("demon", "vampire", "shadow", "alucard"):      # glowing iris
            iris_l = (0.6 + 0.45 * fib * radial
                      + 0.5 * np.exp(-((ir - 0.3) / 0.08) ** 2)) * limbal
            if sty == "vampire":                                    # anime rings
                iris_l = iris_l * np.where(((ir * 4) % 1.0) < 0.14, 0.45, 1.0)
        hot_k = {"demon": 2.6, "vampire": 2.2, "shadow": 3.0, "cat": 2.2, "alucard": 3.0}.get(sty, 1.8)
        hot = np.clip(fib * radial - 0.5, 0, 1)[..., None] * hot_k
        if sty == "cat":                                            # warm glow round the pupil
            hot = np.maximum(hot, smoothstep(0.7, 0.1, ir)[..., None] * 0.8)
        iris_c = self.iris_a * (1 - hot) + self.iris_hot * hot
        is_iris = (ir < 1.0) & self.ball
        if sty in ("cat", "reptile", "alucard"):                    # vertical slit
            hw = pr * (0.22 if sty == "alucard" else 0.45)
            is_pupil = (np.abs(px) / hw + (py / 0.92) ** 2) < 1
        elif sty == "machine":                                      # 8-blade aperture
            seg = 2 * math.pi / 8
            a = (theta % seg) - seg / 2
            is_pupil = ir < pr * 1.15 * math.cos(seg / 2) / np.cos(a)
        elif sty in ("demon", "vampire"):                           # pinpoint
            is_pupil = ir < pr * 0.42
        elif sty == "shadow":
            is_pupil = ir < pr * 0.6
        else:
            is_pupil = ir < pr
        is_pupil = is_pupil & self.ball
        iris_l = np.where(is_pupil, 0.0, iris_l)
        if sty in ("human", "demon", "vampire", "shadow"):
            ring = pr * (0.42 if sty in ("demon", "vampire") else 0.6 if sty == "shadow" else 1.0)
            iris_l = np.where(is_iris & ~is_pupil & (ir < ring + 0.05), 0.95, iris_l)

        eye_l = np.where(is_iris, iris_l, scl_l)
        eye_c = np.where(is_iris[..., None], iris_c, scl_c)

        # specular highlight on the cornea
        hx, hy = R * g[0] - 0.13, R * g[1] - 0.14
        hl = np.exp(-(((X - hx) ** 2 + (Y - hy) ** 2) / 0.0028))
        eye_l = np.maximum(eye_l, hl * shadow)
        eye_c = eye_c * (1 - hl[..., None]) + 255 * hl[..., None]

        # waterline (lower lid rim)
        wl = inside & (yb - Y < 0.035)
        eye_l = np.where(wl, 0.55, eye_l)
        eye_c = np.where(wl[..., None], pink, eye_c)

        # skin around the eye
        hi = smoothstep(0.52, 0.78, self.skin)
        skin_l = 0.02 + 0.35 * hi * (self.speck > 0.55)
        sb = base + 0.15
        for k, off, w_, a in ((1.45, -0.13, 0.024, 0.75), (1.85, -0.25, 0.018, 0.45)):
            crease = np.abs(Y - (yt_open * k + off * sb)) < w_ * (0.5 + base)
            skin_l = np.where(crease & (Y < 0), skin_l + a * base, skin_l)
        under = np.abs(Y - (yb * 1.3 + 0.09)) < 0.02 * (0.5 + base)
        skin_l = np.where(under & (Y > 0), skin_l + 0.4 * base, skin_l)
        # upper-lid rim + lashes
        above = yt - Y
        rim = (above >= 0) & (above < max(0.045, self.dy)) & (t < 1)
        lash_zone = (above > 0) & (above < 0.10 + 0.16 * base * open_) & (t < 0.97)
        phase = X * 34 + above * 22 * np.sign(X)
        lash = lash_zone & ((phase % 1.0) < 0.22)
        skin_l = np.where(lash, 0.80, skin_l)
        skin_l = np.where(rim, 0.95, skin_l)
        lowrim = (Y - yb >= 0) & (Y - yb < max(0.03, self.dy)) & (t < 1)
        skin_l = np.where(lowrim, 0.7, skin_l)
        skin_mix = np.clip(self.skin * 1.2 - 0.2, 0, 1)[..., None]
        if sty == "reptile":                                        # scales
            sc = (np.sin(X * 38) + np.sin((X * 0.5 + Y * 0.866) * 38)
                  + np.sin((X * 0.5 - Y * 0.866) * 38))
            skin_l = np.where(~rim & ~lash, skin_l + 0.3 * (sc > 1.5), skin_l)
        elif sty == "machine":                                      # panel seams
            seam = ((np.abs(X * 5) % 1.0) < 0.04) | ((np.abs(Y * 5) % 1.0) < 0.04)
            skin_l = np.where(seam & ~rim & ~lash, skin_l + 0.3, skin_l)
            skin_mix = skin_mix * 0.2
        elif sty in ("shadow", "alucard"):                          # eyes out of darkness
            skin_l = np.where(rim | lowrim, skin_l * 0.6, skin_l * 0.25)
        skin_c = np.array([175, 160, 160], np.float32) * (1 - skin_mix) + red * skin_mix
        skin_c = np.where((rim | lowrim)[..., None], self.rimc, skin_c)
        skin_l = skin_l * self.vignette

        lum = np.where(inside, eye_l, skin_l)
        col = np.where(inside[..., None], eye_c, skin_c)

        return lum.astype(np.float32), col.astype(np.float32)

    # --------------------------------------------------------------
    def _glitch(self, idx, col, now, agitation):
        rng = self.rng
        if now >= self.next_glitch:
            dur = rng.uniform(0.08, 0.35)
            self.glitch_until = now + dur
            self.next_glitch = now + dur + rng.uniform(0.6, 5.0) * (1 - 0.8 * agitation)
            self.bands = []
            for _ in range(rng.integers(1, 5)):
                r0 = int(rng.integers(0, self.rows - 2))
                h = int(rng.integers(1, max(2, self.rows // 8)))
                self.bands.append((r0, min(self.rows, r0 + h), int(rng.integers(-14, 15)),
                                   int(rng.integers(1, 4))))
        if now < self.glitch_until:
            for r0, r1, sh, split in self.bands:
                jitter = int(rng.integers(-2, 3))
                idx[r0:r1] = np.roll(idx[r0:r1], sh + jitter, axis=1)
                band = np.roll(col[r0:r1], sh + jitter, axis=1)
                band[..., 0] = np.roll(band[..., 0], split, axis=1)
                band[..., 1] = np.roll(band[..., 1], -split, axis=1)
                band[..., 2] = np.roll(band[..., 2], -split, axis=1)
                col[r0:r1] = band
        elif agitation > 0.5:                      # fast cursor: global RGB split
            col = col.copy()
            col[..., 0] = np.roll(col[..., 0], 1, axis=1)
            col[..., 1] = np.roll(col[..., 1], -1, axis=1)
            col[..., 2] = np.roll(col[..., 2], -1, axis=1)
        return idx, col


# ---------------------------------------------------------------- behaviour
class EyeState:
    """Shared, time-based behaviour: cursor speed, blinking, pupil, idle saccades.
    Call update(now, cursor) often (e.g. 60 Hz); read .cur .look .open .pupil .agitation."""

    def __init__(self):
        self.rng = np.random.default_rng()
        self.now = time.monotonic()
        self.cur = (0.0, 0.0)
        self.look = (0.0, 0.0)
        self.last_move = self.now
        self.speed = 0.0
        self.open = 1.0
        self.pupil = 1.0
        self.agitation = 0.0
        self.blink_at = self.now + 3
        self.blink_dur = 0.0
        self.blink_start = 0.0
        self.idle_target = (0.0, 0.0)
        self.next_saccade = 0.0
        self.idle_after = 4.0               # s without cursor motion before looking around
        self.saccade = (260, 150)           # px range of idle glances around the cursor
        self.saccade_every = (1.5, 4.0)     # s between idle glances
        self.idle = False

    def update(self, now, p):
        dt = max(1e-3, now - self.now)
        self.now = now
        if p is not None:
            d = math.hypot(p[0] - self.cur[0], p[1] - self.cur[1])
            if d > 0.5:
                self.last_move = now
            self.speed += (d / dt - self.speed) * (1 - math.exp(-7.1 * dt))
            self.cur = p
        idle = now - self.last_move
        self.idle = idle > self.idle_after
        rng = self.rng

        # blinking
        if now >= self.blink_at:
            self.blink_dur = rng.uniform(0.16, 0.24)
            self.blink_start = now
            self.blink_at = now + rng.uniform(2.5, 8.0)
            if rng.random() < 0.15:                 # double blink
                self.blink_at = now + 0.35
        if self.blink_dur and now - self.blink_start < self.blink_dur:
            self.open = abs(math.cos(math.pi * (now - self.blink_start) / self.blink_dur))
        else:
            self.blink_dur = 0.0
            self.open = min(1.0, self.open + 4.0 * dt)

        # pupil & agitation
        self.agitation = min(1.0, self.speed / 3500)
        target_p = 1.3 if idle > 3 else 1.0 - 0.35 * self.agitation
        self.pupil += (target_p - self.pupil) * (1 - math.exp(-3.25 * dt))
        if abs(target_p - self.pupil) < 0.002:
            self.pupil = target_p

        # idle saccades around the last cursor position
        look = self.cur
        if idle > self.idle_after:
            if now >= self.next_saccade:
                sx, sy = self.saccade
                self.idle_target = (rng.uniform(-sx, sx), rng.uniform(-sy, sy))
                self.next_saccade = now + rng.uniform(*self.saccade_every)
            look = (self.cur[0] + self.idle_target[0], self.cur[1] + self.idle_target[1])
        self.look = look
        return dt


class Gaze:
    """Per-monitor eye direction, eased toward the look point."""

    def __init__(self):
        self.yaw = self.pitch = 0.0
        self.rng = np.random.default_rng()
        self.wander = None
        self.next_wander = 0.0

    def look_for(self, st, x, y, w, h):
        """Look point for the eye of monitor (x, y, w, h). While idle, an eye whose
        monitor does not hold the cursor glances around on its own instead of
        staring sideways at the cursor on another screen."""
        cx, cy = st.cur
        if not st.idle or (x <= cx < x + w and y <= cy < y + h):
            return st.look
        if st.now >= self.next_wander or self.wander is None:
            r = self.rng
            self.wander = (x + w / 2 + r.uniform(-0.45, 0.45) * w,
                           y + h / 2 + r.uniform(-0.4, 0.4) * h)
            self.next_wander = st.now + r.uniform(*st.saccade_every)
        return self.wander

    def update(self, look, cx, cy, height, dt):
        dist = height * 0.75
        tyaw = max(-0.62, min(0.62, math.atan2(look[0] - cx, dist)))
        tpitch = max(-0.42, min(0.42, math.atan2(look[1] - cy, dist)))
        k = 1 - math.exp(-8.6 * dt)
        dyaw, dpitch = (tyaw - self.yaw) * k, (tpitch - self.pitch) * k
        if abs(dyaw) + abs(dpitch) < 2e-4:          # settled: snap, stop easing
            self.yaw, self.pitch = tyaw, tpitch
        else:
            self.yaw += dyaw
            self.pitch += dpitch


def eye_dirty(eye, state, gaze, last_key):
    """Should this frame be redrawn? Returns (dirty, key)."""
    now = state.now
    key = (round(gaze.yaw, 5), round(gaze.pitch, 5), round(state.open, 4), round(state.pupil, 4))
    if eye is None:
        return True, key
    glitching = now < eye.glitch_until or now >= eye.next_glitch
    shimmer_due = now - getattr(eye, "_noise_t", -1.0) >= 1 / SHIMMER_HZ - 0.005
    return key != last_key or glitching or shimmer_due, key


# ---------------------------------------------------------------- extra small eyes
def big_scale(count):
    """Size of the big eye for `count` small eyes: shrinks to make room."""
    return (1.0 if count <= 4 else 0.75 if count <= 6 else 0.7 if count <= 8
            else 0.62 if count <= 12 else 0.55 if count <= 21 else 0.47)


# (x, y, size): centre as fractions of the screen, size as a fraction of its height.
# Placed around the big eye's opening; the first `count` are used.
SMALL_LAYOUT = [
    (0.11, 0.15, 0.28), (0.89, 0.14, 0.25), (0.10, 0.85, 0.24), (0.90, 0.85, 0.29),
    (0.31, 0.92, 0.15), (0.69, 0.08, 0.16), (0.50, 0.06, 0.12), (0.53, 0.94, 0.13),
    # 9+: smaller ones into the gaps left over
    (0.05, 0.50, 0.17), (0.95, 0.50, 0.17), (0.30, 0.08, 0.17), (0.72, 0.92, 0.17),
]
MAX_SMALL = 24                  # past the layout: tiny ones packed into any free gap


class SmallEyes:
    """A few smaller eyes drawn into the big eye's cell grid. Each has its own
    blinking / pupil / idle glances and looks at the cursor from its own spot."""

    def __init__(self, cols, rows, nchar, seed, count, scale=1.0):
        self.items = []
        rng = np.random.default_rng(seed)
        free = ~self._big_eye_zone(cols, rows, scale)
        prng = np.random.default_rng(seed + 7)
        for i in range(max(0, min(count, MAX_SMALL))):
            if i < len(SMALL_LAYOUT):
                fx, fy, fs = SMALL_LAYOUT[i]
                min_r = 16 if i < 8 else 12
            else:                                             # swarm: anywhere, small
                fx, fy, fs = prng.uniform(0, 1), prng.uniform(0, 1), 0.13
                min_r = 8
            spot = self._place(free, cols, rows, fx, fy, fs, min_r)
            if spot is None:
                continue
            r0, c0, r, c, oval = spot
            free[r0:r0 + r, c0:c0 + c] &= ~oval              # no overlap between small eyes
            eye = Eye(c, r, seed * 31 + i, nchar, quant=0.03,
                      tex_seed=seed * 31 + r * 1000 + c)      # same size: same cache
            st = EyeState()
            st.blink_at = st.now + rng.uniform(0.5, 9.0)     # don't blink in unison
            # idle: each looks around on its own, wide and at its own pace
            st.idle_after = rng.uniform(1.0, 5.0)
            st.saccade = (2600, 1500)
            st.saccade_every = (0.8, 3.5)
            yy, xx = np.mgrid[0:r, 0:c].astype(np.float32)
            ell = np.hypot((xx + 0.5 - c / 2) / (c / 2), (yy + 0.5 - r / 2) / (r / 2))
            fade = smoothstep(1.0, 0.7, ell)                  # soft oval edge, no box
            self.items.append(dict(eye=eye, st=st, gaze=Gaze(), key=None,
                                   r0=r0, c0=c0, r=r, c=c, fade=fade))

    @staticmethod
    def _big_eye_zone(cols, rows, scale=1.0):
        """Cells the big eye's lids can reach (any gaze), plus rim margins."""
        s = rows * CH / 2 * scale
        xs = ((np.arange(cols) + 0.5) * CW - cols * CW / 2) / s
        ys = ((np.arange(rows) + 0.5) * CH - rows * CH / 2) / s
        X, Y = np.meshgrid(xs, ys)
        W = min(1.6, float(xs.max()) * 0.9)
        t = np.abs(X) / W
        base = np.clip(1 - t * t, 0, 1) ** 0.8
        top = -0.68 * base - 0.05 * X / W + 0.04 - 0.22 * 0.42 * base - 0.10
        bot = 0.50 * base - 0.03 * X / W + 0.04 + 0.08 * 0.42 * base
        bot = bot * 1.3 + 0.13                                # under-eye line
        return (t < 1.06) & (Y > top) & (Y < bot)

    @staticmethod
    def _place(free, cols, rows, fx, fy, fs, min_r=16):
        """Biggest oval (down to min_r rows) that fits into free cells, as close
        to the wanted spot as possible. -> (r0, c0, r, c, oval) or None."""
        r = max(18 if min_r >= 16 else min_r, int(rows * fs))
        while r >= min_r:
            c = min(cols, int(r * CH * 1.9 / CW))
            yy, xx = np.mgrid[0:r, 0:c]
            oval = np.hypot((xx + 0.5 - c / 2) / (c / 2), (yy + 0.5 - r / 2) / (r / 2)) < 0.95
            want_r, want_c = fy * rows - r / 2, fx * cols - c / 2
            best = None
            for r0 in range(0, rows - r + 1):
                for c0 in range(0, cols - c + 1, 2):
                    d = (r0 - want_r) ** 2 * (CH / CW) ** 2 + (c0 - want_c) ** 2
                    if best is not None and d >= best[0]:
                        continue
                    if np.all(free[r0:r0 + r, c0:c0 + c][oval]):
                        best = (d, r0, c0)
            if best is not None:
                return best[1], best[2], r, c, oval
            r -= 2
        return None

    def set_color(self, rgb):
        if getattr(self, "color", None) == tuple(rgb):
            return
        self.color = tuple(rgb)
        for it in self.items:
            it["eye"].set_color(rgb)
            it["key"] = None

    def set_iris_color(self, rgb):
        if getattr(self, "iris", 0) == rgb:
            return
        self.iris = rgb
        for it in self.items:
            it["eye"].set_iris_color(rgb)
            it["key"] = None

    def set_style(self, style):
        """A style name, or "mix": every small eye gets a different style."""
        if getattr(self, "style", None) == style:
            return
        self.style = style
        order = list(STYLES)
        np.random.default_rng(len(self.items)).shuffle(order)
        for i, it in enumerate(self.items):
            it["eye"].set_style(order[i % len(order)] if style == "mix" else style)
            it["key"] = None

    def step(self, now, cur, ox, oy, height, dt):
        """cur: cursor px; (ox, oy): screen px of grid cell (0, 0). Returns dirty."""
        dirty = False
        for it in self.items:
            it["st"].update(now, cur)
            cx = ox + (it["c0"] + it["c"] / 2) * CW
            cy = oy + (it["r0"] + it["r"] / 2) * CH
            it["gaze"].update(it["st"].look, cx, cy, height * 1.2, dt)
            d, it["key"] = eye_dirty(it["eye"], it["st"], it["gaze"], it["key"])
            dirty |= d
        return dirty

    def composite(self, idx, packed):
        """Draw the small eyes into the big eye's (idx, packed) in place: per cell
        the small eye replaces the big one inside its oval; on the soft rim the
        brighter glyph wins, so it blends into the skin around."""
        for it in self.items:
            st, g = it["st"], it["gaze"]
            si, sp = it["eye"].render(g.yaw, g.pitch, st.open, st.pupil, st.now, st.agitation)
            f = it["fade"]
            si = (si * f).astype(np.intp)
            rgb = np.stack([(sp >> 16) & 255, (sp >> 8) & 255, sp & 255], -1) * f[..., None]
            rgb = rgb.astype(np.uint32)
            sp = (rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2]
            sl = (slice(it["r0"], it["r0"] + it["r"]), slice(it["c0"], it["c0"] + it["c"]))
            win = (f > 0.6) | (si >= idx[sl])
            idx[sl] = np.where(win, si, idx[sl])
            packed[sl] = np.where(win, sp, packed[sl])
