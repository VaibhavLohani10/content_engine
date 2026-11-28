"""
Diwali decorations, drawn with code - no image files needed.
Used by diwali_short_generator.py (keep both files in the same folder).

What it draws
  * a night-sky gradient with a faint golden rangoli / mandala
  * a string of twinkling fairy lights along the top
  * a row of diyas (clay lamps) with flickering flames along the bottom
  * fireworks that burst on a schedule (with glowing particles and trails)
  * twinkling sparkles in the background

Everything is deterministic (seeded), so the same video renders the same way every time.
Every layer has a  draw(frame, t)  method; t is the time in seconds.
"""
import math
import random

import numpy as np
from PIL import Image, ImageDraw


# ---------------------------------------------------------------- small helpers

def lerp_color(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def gradient_background(w, h, top, bottom, vignette=0.30):
    """Vertical gradient from `top` to `bottom` with slightly darker corners."""
    y = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    t = np.array(top, np.float32)[None, None, :]
    b = np.array(bottom, np.float32)[None, None, :]
    arr = np.broadcast_to(t + (b - t) * y, (h, w, 3)).copy()
    if vignette:
        xs = np.linspace(-1, 1, w, dtype=np.float32)[None, :]
        ys = np.linspace(-1, 1, h, dtype=np.float32)[:, None]
        arr *= (1.0 - vignette * ((xs ** 2 + ys ** 2) / 2.0))[:, :, None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def radial_glow(radius, color, peak=0.6, power=2.0):
    """Soft round glow (RGBA) that fades to nothing at the edge."""
    radius = max(2, int(radius))
    n = radius * 2 + 1
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    d = np.sqrt((xx - radius) ** 2 + (yy - radius) ** 2) / radius
    a = np.clip(1.0 - d, 0.0, 1.0) ** power * peak
    arr = np.zeros((n, n, 4), np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = color
    arr[..., 3] = (a * 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def scaled_alpha(sprite, k):
    out = sprite.copy()
    out.putalpha(sprite.getchannel("A").point(lambda v: int(v * k)))
    return out


GLOW_LEVELS = [0.25, 0.45, 0.65, 0.85, 1.0]


# ---------------------------------------------------------------- mandala

def paint_mandala(img, cx, cy, radius, color, alpha=0.13, ss=2):
    """Faint line-art rangoli (rings of petals) painted into the background image."""
    size = int(radius * 2) + 4
    tile = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    c = size * ss / 2
    R = radius * ss
    col = (color[0], color[1], color[2], int(255 * alpha))
    lw = max(2, int(R * 0.008))

    def petal(angle, inner, length, half):
        left, right = [], []
        for k in range(15):
            t = k / 14
            dist = inner + length * t
            w = half * math.sin(math.pi * t) ** 0.8
            left.append((dist, -w))
            right.append((dist, w))
        ca, sa = math.cos(angle), math.sin(angle)
        return [(c + x * ca - y * sa, c + x * sa + y * ca) for x, y in left + right[::-1]]

    rings = [(8, 0.10, 0.20, 0.075), (16, 0.27, 0.19, 0.058), (24, 0.45, 0.22, 0.055), (32, 0.69, 0.29, 0.05)]
    for ri, (count, inner, length, half) in enumerate(rings):
        for i in range(count):
            ang = 2 * math.pi * i / count + (math.pi / count if ri % 2 else 0)
            pts = petal(ang, inner * R, length * R, half * R)
            d.line(pts + [pts[0]], fill=col, width=lw, joint="curve")
    for frac in (0.08, 0.255, 0.435, 0.665, 0.985):
        r = frac * R
        d.ellipse((c - r, c - r, c + r, c + r), outline=col, width=lw)
    for i in range(48):                                   # ring of little dots
        ang = 2 * math.pi * i / 48
        r, dot = 0.6 * R, R * 0.011
        x, y = c + r * math.cos(ang), c + r * math.sin(ang)
        d.ellipse((x - dot, y - dot, x + dot, y + dot), fill=col)
    tile = tile.resize((size, size), Image.LANCZOS)
    img.paste(tile, (int(cx - size / 2), int(cy - size / 2)), tile)


# ---------------------------------------------------------------- string lights

class StringLights:
    """Swags of fairy lights along the top. paint() draws wire and bulbs, BulbGlow twinkles them."""

    def __init__(self, W, P, colors, wire, swags=3, per_swag=6, y0=15, sag=15, seed=3):
        rng = random.Random(seed)
        self.P, self.W, self.colors, self.wire = P, W, colors, wire
        self.swags, self.y0, self.sag = swags, y0, sag
        self.stem = P(2.6)
        self.bulbs = []
        for s in range(swags):
            x0, x1 = W * s / swags, W * (s + 1) / swags
            for k in range(per_swag):
                u = (k + 0.5) / per_swag
                x = x0 + (x1 - x0) * u
                y = P(y0) + P(sag) * 4 * u * (1 - u)
                self.bulbs.append({
                    "x": x, "y": y, "cy": y + self.stem + P(3.2),
                    "ci": (s * per_swag + k) % len(colors),
                    "phase": rng.uniform(0, 6.28), "speed": rng.uniform(2.2, 4.4),
                })

    def _bulb_sprite(self, color, ss=4):
        P = self.P
        w, h = P(5), P(7)
        img = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rectangle((w * ss * 0.32, 0, w * ss * 0.68, h * ss * 0.2), fill=(150, 120, 60, 255))   # cap
        d.ellipse((0, h * ss * 0.12, w * ss - 1, h * ss - 1), fill=color + (255,))
        d.ellipse((w * ss * 0.22, h * ss * 0.28, w * ss * 0.44, h * ss * 0.48), fill=(255, 255, 255, 170))
        return img.resize((w, h), Image.LANCZOS)

    def paint(self, img):
        P, d = self.P, ImageDraw.Draw(img)
        lw = max(2, P(0.7))
        for s in range(self.swags):
            x0, x1 = self.W * s / self.swags, self.W * (s + 1) / self.swags
            pts = []
            for i in range(41):
                u = i / 40
                pts.append((x0 + (x1 - x0) * u, P(self.y0) + P(self.sag) * 4 * u * (1 - u)))
            d.line(pts, fill=self.wire, width=lw)
            hook = P(1.4)
            d.ellipse((x0 - hook, P(self.y0) - hook, x0 + hook, P(self.y0) + hook), fill=(255, 214, 110))
        sprites = [self._bulb_sprite(c) for c in self.colors]
        for b in self.bulbs:
            d.line((b["x"], b["y"], b["x"], b["y"] + self.stem), fill=self.wire, width=lw)
            sp = sprites[b["ci"]]
            img.paste(sp, (int(b["x"] - sp.width / 2), int(b["y"] + self.stem - P(0.6))), sp)


class BulbGlow:
    def __init__(self, lights, t_offset=0.0):
        self.lights, self.off = lights, t_offset
        self.R = lights.P(12)
        self.glows = [[scaled_alpha(radial_glow(self.R, c, peak=0.8), k) for k in GLOW_LEVELS] for c in lights.colors]

    def draw(self, frame, t):
        t += self.off
        for b in self.lights.bulbs:
            lvl = max(0, min(4, int(round(2 + 2 * math.sin(t * b["speed"] + b["phase"])))))
            g = self.glows[b["ci"]][lvl]
            frame.paste(g, (int(b["x"] - self.R), int(b["cy"] - self.R)), g)


# ---------------------------------------------------------------- diyas

def flame_frames(w, h, n=12, ss=4):
    """n flame pictures with a little flicker, to loop."""
    frames = []
    for k in range(n):
        ph = 2 * math.pi * k / n
        hm = 1 + 0.10 * math.sin(ph) + 0.06 * math.sin(3 * ph + 1.3)
        wm = 1 + 0.07 * math.sin(2 * ph + 2.0)
        lean = 0.16 * w * math.sin(2 * ph + 0.7) + 0.06 * w * math.sin(5 * ph)
        img = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        def teardrop(sw, sh, color, lean_k):
            height, half_max = h * ss * 0.94 * hm * sh, w * ss * 0.5 * wm * sw
            cx, yb = w * ss / 2, h * ss * 0.97
            left, right = [], []
            for i in range(22):
                t = i / 21
                half = half_max * 2 * math.sqrt(max(t * (1 - t), 0)) * (1 - 0.25 * t)
                x = cx + lean * ss * lean_k * t * t
                y = yb - height * t
                left.append((x - half, y))
                right.append((x + half, y))
            d.polygon(left + right[::-1], fill=color)

        teardrop(1.0, 1.0, (255, 128, 24, 235), 1.0)
        teardrop(0.68, 0.78, (255, 200, 60, 255), 0.85)
        teardrop(0.34, 0.50, (255, 250, 215, 255), 0.7)
        frames.append(img.resize((w, h), Image.LANCZOS))
    return frames


def diya_body(w, h, body, gold, ss=4):
    """A clay lamp: curved bowl, golden rim, a row of dots, a small foot. Returns (sprite, oil_y_fraction)."""
    W, H = w * ss, h * ss
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    top = 0.24 * H
    a, b = W * 0.48, (H - top) * 0.80
    cx = W / 2
    foot = lerp_color(body, (0, 0, 0), 0.25)
    d.ellipse((W * 0.30, H * 0.84, W * 0.70, H - 1), fill=foot + (255,))                  # foot
    pts = [(cx + a * math.cos(th), top + b * math.sin(th)) for th in np.linspace(0, math.pi, 40)]
    d.polygon(pts, fill=body + (255,))                                                       # bowl
    d.polygon(pts, outline=lerp_color(body, (255, 255, 255), 0.25) + (255,), width=max(1, ss // 2))
    d.ellipse((W * 0.04, top - 0.09 * H, W * 0.96, top + 0.11 * H), fill=gold + (255,))      # rim
    d.ellipse((W * 0.12, top - 0.05 * H, W * 0.88, top + 0.07 * H), fill=(86, 38, 8, 255))   # oil
    d.ellipse((cx - W * 0.03, top - 0.03 * H, cx + W * 0.03, top + 0.04 * H), fill=(30, 14, 4, 255))   # wick
    for k in range(-2, 3):                                                                   # dots
        ang = math.pi / 2 + k * 0.36
        x, y = cx + a * 0.70 * math.cos(ang), top + b * 0.70 * math.sin(ang)
        r = W * 0.022
        d.ellipse((x - r, y - r, x + r, y + r), fill=gold + (255,))
    return img.resize((w, h), Image.LANCZOS), 0.24


class DiyaRow:
    def __init__(self, W, P, body, gold, count=5, size=42, base_y=620, margin=40):
        self.P, self.count = P, count
        self.w = P(size)
        self.h = int(self.w * 0.42)
        self.body, self.oil_frac = diya_body(self.w, self.h, body, gold)
        self.flame_w, self.flame_h = P(size * 0.34), P(size * 0.58)
        self.flames = flame_frames(self.flame_w, self.flame_h)
        self.glow_r = P(size * 0.9)
        self.glows = [scaled_alpha(radial_glow(self.glow_r, (255, 150, 40), peak=0.6), k) for k in GLOW_LEVELS]
        self.items = []
        for i in range(count):
            gx = 180 if count == 1 else margin + (360 - 2 * margin) * i / (count - 1)
            cx = P(gx)
            by = P(base_y) - self.h
            self.items.append({"cx": cx, "by": by, "oil_y": by + self.oil_frac * self.h, "phase": i * 3 + (i % 2) * 1.7})

    def paint(self, img):
        for it in self.items:
            img.paste(self.body, (int(it["cx"] - self.w / 2), int(it["by"])), self.body)


class DiyaFlames:
    def __init__(self, row, t_offset=0.0):
        self.row, self.off = row, t_offset

    def draw(self, frame, t):
        row = self.row
        t += self.off
        for it in row.items:
            k = int(t * 13 + it["phase"])
            fr = row.flames[k % len(row.flames)]
            lvl = max(0, min(4, int(round(2.4 + 1.6 * math.sin(t * 7.0 + it["phase"])))))
            cy_flame = it["oil_y"] - row.flame_h * 0.45
            g = row.glows[lvl]
            frame.paste(g, (int(it["cx"] - row.glow_r), int(cy_flame - row.glow_r)), g)
            frame.paste(fr, (int(it["cx"] - fr.width / 2), int(it["oil_y"] - fr.height + 3)), fr)


# ---------------------------------------------------------------- fireworks

class Fireworks:
    """bursts: list of (start_seconds, x_px, y_px, radius_px, palette) where palette is a list of RGB colours."""

    DURATION = 1.8
    TRAIL = 6

    def __init__(self, P, bursts, particles=72, opacity=1.0, seed=7):
        self.P, self.opacity = P, opacity
        self.bursts = []
        for bi, (t0, x, y, r, palette) in enumerate(bursts):
            rng = random.Random(seed * 100 + bi)
            parts = []
            for i in range(particles):
                u = i / particles
                if u < 0.55:
                    speed = rng.uniform(0.88, 1.0)
                elif u < 0.85:
                    speed = rng.uniform(0.62, 0.80)
                else:
                    speed = rng.uniform(0.34, 0.50)
                ang = 2 * math.pi * i / particles * 3.0 + rng.uniform(-0.10, 0.10)
                parts.append({
                    "cos": math.cos(ang), "sin": math.sin(ang), "speed": speed,
                    "size": P(rng.uniform(1.5, 2.5)),
                    "color": rng.choice(palette) if rng.random() > 0.15 else (255, 250, 235),
                    "ph": rng.uniform(0, 6.28),
                })
            glow_r = max(4, int(r * 0.95))
            glow = dd_glow(glow_r, palette[0])
            flash = dd_glow(max(4, int(r * 0.55)), (255, 240, 200), peak=0.95)
            self.bursts.append({"t0": t0, "x": x, "y": y, "r": r, "parts": parts, "glow": glow, "flash": flash,
                                "glow_levels": [scaled_alpha(glow, k) for k in GLOW_LEVELS]})

    def draw(self, frame, t):
        for b in self.bursts:
            local = t - b["t0"]
            if 0 <= local <= self.DURATION:
                self._burst(frame, b, local)

    def _burst(self, frame, b, local):
        R = b["r"]
        span = int(R * 1.55)
        tile = Image.new("RGBA", (span * 2, span * 2), (0, 0, 0, 0))
        op = self.opacity
        tau = local / self.DURATION
        norm = 1 - math.exp(-4.0)

        def ease(x):
            return (1 - math.exp(-4.0 * x)) / norm

        # soft coloured glow that lingers, and a bright flash at the start
        fade_all = max(0.0, 1 - tau ** 1.6)
        lvl = min(4, int(fade_all * 4.99))
        g = b["glow_levels"][lvl]
        tile.alpha_composite(scaled_alpha(g, 0.45 * op), (span - g.width // 2, span - g.height // 2))
        if local < 0.28:
            f = (1 - local / 0.28) * op
            fl = scaled_alpha(b["flash"], f)
            tile.alpha_composite(fl, (span - fl.width // 2, span - fl.height // 2))

        layer = Image.new("RGBA", tile.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for p in b["parts"]:
            shimmer = 1.0 if tau < 0.55 else 0.5 + 0.5 * abs(math.sin(local * 29 + p["ph"]))
            for k in range(self.TRAIL + 1):
                tt = tau - k * 0.032
                if tt < 0:
                    break
                fade = max(0.0, 1 - tt ** 2.6)
                if fade <= 0:
                    continue
                e = ease(tt)
                x = span + p["cos"] * p["speed"] * R * e
                y = span + p["sin"] * p["speed"] * R * e + R * 0.50 * tt * tt
                if k == 0:
                    a, size = fade * shimmer * op, p["size"] * (1 - 0.35 * tt)
                else:
                    a = fade * shimmer * op * 0.75 * (1 - k / (self.TRAIL + 1)) ** 1.4
                    size = p["size"] * (1 - 0.35 * tt) * (1 - 0.11 * k)
                col = lerp_color(p["color"], (255, 120, 40), min(1.0, tt * 0.55))
                if k == 0:
                    for gr, ga in ((3.2, 0.12), (2.0, 0.26)):
                        s2 = size * gr
                        d.ellipse((x - s2, y - s2, x + s2, y + s2), fill=col + (int(255 * a * ga),))
                d.ellipse((x - size, y - size, x + size, y + size), fill=col + (int(255 * min(1.0, a)),))
        tile.alpha_composite(layer)
        frame.paste(tile, (int(b["x"] - span), int(b["y"] - span)), tile)


def dd_glow(radius, color, peak=0.6):
    return radial_glow(radius, color, peak=peak, power=1.8)


# ---------------------------------------------------------------- twinkles

class Twinkles:
    """Little 4-point stars that fade in and out. They blend with the background colour underneath."""

    def __init__(self, base_img, P, count=38, color=(255, 240, 200), seed=5, t_offset=0.0):
        rng = random.Random(seed)
        W, H = base_img.size
        self.off, self.color = t_offset, color
        self.items = []
        for _ in range(count):
            x = rng.uniform(P(16), W - P(16))
            y = rng.uniform(P(40), H - P(16))
            self.items.append({
                "x": x, "y": y, "size": P(rng.uniform(1.4, 3.2)),
                "phase": rng.uniform(0, 6.28), "speed": rng.uniform(1.4, 3.6),
                "bg": base_img.getpixel((int(x), int(y))),
            })

    def draw(self, frame, t):
        t += self.off
        d = ImageDraw.Draw(frame)
        for it in self.items:
            a = (0.5 + 0.5 * math.sin(t * it["speed"] + it["phase"])) ** 2 * 0.95
            if a < 0.08:
                continue
            col = lerp_color(it["bg"], self.color, a)
            s = it["size"] * (0.6 + 0.4 * a)
            w = max(1, int(it["size"] * 0.35))
            x, y = it["x"], it["y"]
            d.line((x - s, y, x + s, y), fill=col, width=w)
            d.line((x, y - s, x, y + s), fill=col, width=w)
            r = max(1, w)
            d.ellipse((x - r, y - r, x + r, y + r), fill=col)


# ---------------------------------------------------------------- everything together

class DiwaliDecor:
    """Builds the painted background for one theme and the animated layers for each scene."""

    def __init__(self, W, H, P, theme, cfg):
        self.W, self.H, self.P, self.t, self.cfg = W, H, P, theme, cfg
        self.base = None
        self.lights = None
        self.diyas = None
        self.glow = None

    def paint_background(self):
        W, H, P, t, cfg = self.W, self.H, self.P, self.t, self.cfg
        img = gradient_background(W, H, t["bg_top"], t["bg_bottom"])
        m = cfg.get("mandala", {})
        if m.get("enabled", True):
            paint_mandala(img, W / 2, H * 0.56, W * 0.62, t["mandala"], m.get("alpha", 0.13))

        d = ImageDraw.Draw(img)
        band = P(7)
        for rect in ((0, 0, W, band), (0, H - band, W, H), (0, 0, band, H), (W - band, 0, W, H)):
            d.rectangle(rect, fill=t["band"])
        inset = P(12)
        d.rounded_rectangle((inset, inset, W - inset - 1, H - inset - 1), radius=P(7),
                            outline=t["frame_line"], width=max(2, P(1.4)))

        sl = cfg.get("string_lights", {})
        if sl.get("enabled", True):
            self.lights = StringLights(W, P, t["bulbs"], t["wire"], sl.get("swags", 3), sl.get("bulbs_per_swag", 6))
            self.lights.paint(img)
        dy = cfg.get("diyas", {})
        if dy.get("enabled", True):
            self.diyas = DiyaRow(W, P, t["diya_body"], t["diya_gold"], dy.get("count", 5), dy.get("size", 42),
                                 dy.get("base_y", 620))
            self.diyas.paint(img)
        self.base = img
        return img

    def bursts(self, scene):
        """[(start, x_px, y_px, radius_px, palette), ...] for 'question' or 'answer'."""
        fw = self.cfg.get("fireworks", {})
        if not fw.get("enabled", True):
            return []
        out = []
        pals = self.t["fireworks"]
        for entry in fw.get(scene, []):
            start, x, y, r = entry[:4]
            idx = int(entry[4]) if len(entry) > 4 else 0
            out.append((float(start), self.P(x), self.P(y), self.P(r), pals[idx % len(pals)]))
        return out

    def layers(self, scene, t_offset=0.0):
        """(behind, front): animated layers for behind the text and cards, and layers drawn on top of everything."""
        behind, front = [], []
        tw = self.cfg.get("twinkles", {})
        if tw.get("enabled", True):
            behind.append(Twinkles(self.base, self.P, tw.get("count", 38), t_offset=t_offset))
        if self.lights is not None:
            behind.append(BulbGlow(self.lights, t_offset))
        if self.diyas is not None:
            behind.append(DiyaFlames(self.diyas, t_offset))
        fw = self.cfg.get("fireworks", {})
        bursts = self.bursts(scene)
        if bursts:
            on_top = scene == "answer" and fw.get("answer_in_front", True)
            opacity = fw.get("answer_opacity", 0.85) if scene == "answer" else fw.get("question_opacity", 0.75)
            (front if on_top else behind).append(Fireworks(self.P, bursts, fw.get("particles", 72), opacity))
        return behind, front