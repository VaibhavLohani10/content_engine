"""
Christmas and New Year decorations, drawn with code - no image files needed.
Used by christmas_short_generator.py (keep both files in the same folder).
It reuses the building blocks of Scripts/diwali/diwali_decor.py (string lights, twinkles, fireworks).

What it draws
  * a gradient sky with a faint snowflake (or a big year number for the New Year look)
  * a candy-cane border (or a solid gold one)
  * a string of twinkling Christmas lights along the top
  * falling snow
  * a snowy ground along the bottom: pine trees with twinkling baubles and gift boxes,
    or a night-city skyline for the New Year look
  * fireworks that burst on a schedule (New Year look)

Everything is deterministic (seeded), so the same video renders the same way every time.
Every layer has a  draw(frame, t)  method; t is the time in seconds.
"""
import math
import os
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "diwali")))
from diwali_decor import (GLOW_LEVELS, BulbGlow, Fireworks, StringLights, Twinkles,  # noqa: E402
                          dd_glow, gradient_background, lerp_color, radial_glow, scaled_alpha)

__all__ = ["lerp_color", "ChristmasDecor", "DiwaliDecor"]


# ---------------------------------------------------------------- background pieces

def paint_snowflake(img, cx, cy, radius, color, alpha=0.12, ss=2):
    """Faint line-art snowflake painted into the background."""
    size = int(radius * 2) + 4
    tile = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    c, R = size * ss / 2, radius * ss
    col = (color[0], color[1], color[2], int(255 * alpha))
    lw = max(3, int(R * 0.018))
    for i in range(6):
        a = math.pi / 3 * i
        ca, sa = math.cos(a), math.sin(a)
        d.line((c, c, c + R * ca, c + R * sa), fill=col, width=lw)
        for frac, branch in ((0.34, 0.20), (0.58, 0.28), (0.80, 0.18)):
            bx, by = c + R * frac * ca, c + R * frac * sa
            for side in (-1, 1):
                b = a + side * math.pi / 4
                d.line((bx, by, bx + R * branch * math.cos(b), by + R * branch * math.sin(b)), fill=col, width=lw)
    for frac in (0.12, 0.96):
        r = R * frac
        d.ellipse((c - r, c - r, c + r, c + r), outline=col, width=lw)
    tile = tile.resize((size, size), Image.LANCZOS)
    img.paste(tile, (int(cx - size / 2), int(cy - size / 2)), tile)


def paint_year_text(img, cx, cy, text, size, color, alpha=0.10):
    from PIL import ImageFont
    font = None
    for name in ("BebasNeue-Regular.ttf", "DejaVuSans-Bold.ttf"):
        for folder in (os.path.join(HERE, "..", "..", "fonts"), ""):
            try:
                font = ImageFont.truetype(os.path.join(folder, name) if folder else name, int(size))
                break
            except OSError:
                continue
        if font:
            break
    font = font or ImageFont.load_default()
    tile = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((cx, cy), text, font=font, fill=(color[0], color[1], color[2], int(255 * alpha)), anchor="mm")
    img.paste(tile, (0, 0), tile)


def paint_border(img, band_px, color, stripe, candy):
    """Border band round the picture. candy=True draws diagonal candy-cane stripes."""
    W, H = img.size
    d = ImageDraw.Draw(img)
    rects = ((0, 0, W, band_px), (0, H - band_px, W, H), (0, 0, band_px, H), (W - band_px, 0, W, H))
    for r in rects:
        d.rectangle(r, fill=color)
    if not candy:
        return
    yy, xx = np.mgrid[0:H, 0:W]
    period = band_px * 2.4
    on = ((xx + yy) % period) < period / 2
    mask = np.zeros((H, W), bool)
    for x0, y0, x1, y1 in rects:
        mask[y0:y1, x0:x1] = True
    arr = np.asarray(img).copy()
    arr[mask & on] = stripe
    img.paste(Image.fromarray(arr, "RGB"))


# ---------------------------------------------------------------- ground: trees + gifts, or a city skyline

def _tree(d, x, base_y, h, T, ss, rng, ornaments, P):
    """Pine tree with three tiers, snow on the tiers and little baubles. x/base_y/h in supersampled pixels."""
    w = h * 0.62
    trunk_w, trunk_h = w * 0.16, h * 0.14
    d.rectangle((x - trunk_w / 2, base_y - trunk_h, x + trunk_w / 2, base_y), fill=(98, 62, 36))
    top = base_y - trunk_h
    tiers = 3
    tier_h = (h - trunk_h) / tiers * 1.25
    for i in range(tiers):
        tw = w * (1 - 0.25 * i)
        y_bot = top - i * (h - trunk_h) / tiers * 0.80
        y_top = y_bot - tier_h
        col = T["tree"] if i % 2 == 0 else T["tree_dark"]
        d.polygon([(x - tw / 2, y_bot), (x + tw / 2, y_bot), (x, y_top)], fill=col)
        cap = [(x, y_top), (x - tw * 0.20, y_top + tier_h * 0.34), (x - tw * 0.06, y_top + tier_h * 0.28),
               (x, y_top + tier_h * 0.40), (x + tw * 0.08, y_top + tier_h * 0.28), (x + tw * 0.20, y_top + tier_h * 0.34)]
        d.polygon(cap, fill=T["snow"])
        for _ in range(2):                                         # baubles
            by = y_bot - tier_h * rng.uniform(0.18, 0.55)
            half = (tw / 2) * (1 - (y_bot - by) / tier_h) * 0.8
            bx = x + rng.uniform(-1, 1) * half
            br = h * 0.028
            color = T["bulbs"][rng.randrange(len(T["bulbs"]))]
            d.ellipse((bx - br, by - br, bx + br, by + br), fill=color)
            ornaments.append((bx / ss, by / ss, color))
    star_y = top - (tiers - 1) * (h - trunk_h) / tiers * 0.80 - tier_h
    sr = h * 0.07
    pts = []
    for k in range(10):
        a = -math.pi / 2 + k * math.pi / 5
        r = sr if k % 2 == 0 else sr * 0.45
        pts.append((x + r * math.cos(a), star_y + r * math.sin(a)))
    d.polygon(pts, fill=T["accent"])


def _gift(d, x, base_y, w, h, body, ribbon):
    d.rectangle((x - w / 2, base_y - h, x + w / 2, base_y), fill=body)
    d.rectangle((x - w * 0.09, base_y - h, x + w * 0.09, base_y), fill=ribbon)
    d.rectangle((x - w / 2, base_y - h * 0.58, x + w / 2, base_y - h * 0.42), fill=ribbon)
    bw = w * 0.22
    d.ellipse((x - bw * 1.2, base_y - h - bw * 0.7, x, base_y - h + bw * 0.25), outline=ribbon, width=max(2, int(w * 0.07)))
    d.ellipse((x, base_y - h - bw * 0.7, x + bw * 1.2, base_y - h + bw * 0.25), outline=ribbon, width=max(2, int(w * 0.07)))


class GroundTrees:
    """Snowy hills, pine trees and gift boxes along the bottom. paint() draws, TreeGlow twinkles the baubles."""

    def __init__(self, W, H, P, T, count=4, base_y=626, seed=11):
        self.W, self.H, self.P, self.T, self.count, self.base_y = W, H, P, T, count, base_y
        self.seed = seed
        self.ornaments = []

    def paint(self, img):
        W, H, P, T = self.W, self.H, self.P, self.T
        by = P(self.base_y)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rng = random.Random(self.seed)
        # hills
        hill = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
        hd = ImageDraw.Draw(hill)
        for cx, rad, shade in ((0.15, 0.42, 0.9), (0.62, 0.55, 1.0), (1.0, 0.40, 0.92)):
            top = (by - P(20)) * 2 + (0 if shade == 1.0 else P(7) * 2)
            hd.ellipse((W * 2 * cx - W * 2 * rad, top, W * 2 * cx + W * 2 * rad, top + H * 2), fill=lerp_color(T["snow"], T["bg_bottom"], 0.0 if shade == 1.0 else 0.12) + (255,))
        hill = hill.resize((W, H), Image.LANCZOS)
        layer.alpha_composite(hill)
        # trees (supersampled)
        big = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
        bd = ImageDraw.Draw(big)
        n = self.count
        for i in range(n):
            x = W * (i + 0.5) / n + rng.uniform(-P(8), P(8))
            h = P(rng.uniform(40, 58))
            _tree(bd, x * 2, (by - P(6) + rng.uniform(-P(3), P(3))) * 2, h * 2, T, 2, rng, self.ornaments, P)
        # gifts in the gaps
        for i in range(n - 1):
            x = W * (i + 1) / n + rng.uniform(-P(6), P(6))
            for j in range(rng.choice((1, 2))):
                body = T["bulbs"][rng.randrange(len(T["bulbs"]))]
                rib = (255, 250, 240) if sum(body) < 560 else T["band"]
                gw, gh = P(rng.uniform(13, 19)), P(rng.uniform(11, 16))
                _gift(bd, (x + j * gw * 0.95) * 2, (by + P(5)) * 2, gw * 2, gh * 2, body, rib)
        big = big.resize((W, H), Image.LANCZOS)
        layer.alpha_composite(big)
        img.paste(layer, (0, 0), layer)


class Skyline:
    """Night-city skyline with lit windows (New Year look)."""

    def __init__(self, W, H, P, T, base_y=626, seed=21):
        self.W, self.H, self.P, self.T, self.base_y, self.seed = W, H, P, T, base_y, seed
        self.ornaments = []

    def paint(self, img):
        W, H, P, T = self.W, self.H, self.P, self.T
        rng = random.Random(self.seed)
        by = P(self.base_y) + P(14)
        d = ImageDraw.Draw(img)
        body = lerp_color(T["bg_bottom"], (0, 0, 0), 0.70)
        x = -P(4)
        while x < W:
            bw = P(rng.uniform(16, 30))
            bh = P(rng.uniform(26, 62))
            d.rectangle((x, by - bh, x + bw, H), fill=body)
            if rng.random() < 0.3:
                d.polygon([(x + bw * 0.3, by - bh), (x + bw * 0.5, by - bh - P(8)), (x + bw * 0.7, by - bh)], fill=body)
            for wy in range(int(by - bh + P(5)), int(by - P(3)), P(6) or 6):
                for wx in range(int(x + P(3)), int(x + bw - P(3)), P(5) or 5):
                    if rng.random() < 0.42:
                        warm = (255, 214, 120) if rng.random() < 0.8 else (255, 245, 220)
                        d.rectangle((wx, wy, wx + max(2, P(1.8)), wy + max(2, P(2.6))), fill=warm)
            x += bw + P(rng.uniform(0, 2))


# ---------------------------------------------------------------- animated layers

class Snowfall:
    """Soft snowflakes drifting down. Several sizes and speeds for depth."""

    def __init__(self, W, H, P, count=70, color=(255, 255, 255), seed=13, t_offset=0.0):
        rng = random.Random(seed)
        self.W, self.H, self.off = W, H, t_offset
        self.sprites = []
        for r in (P(0.9), P(1.4), P(2.0), P(2.8)):
            g = radial_glow(r * 2.2, color, peak=0.55, power=1.2)
            core = Image.new("RGBA", g.size, (0, 0, 0, 0))
            cd = ImageDraw.Draw(core)
            c = g.width / 2
            cd.ellipse((c - r, c - r, c + r, c + r), fill=color + (235,))
            g.alpha_composite(core)
            self.sprites.append(g)
        self.items = []
        for _ in range(count):
            size = rng.choices(range(4), weights=(4, 4, 3, 2))[0]
            self.items.append({
                "x": rng.uniform(0, W), "y": rng.uniform(0, H), "size": size,
                "speed": P(rng.uniform(16, 30)) * (0.7 + 0.45 * size), "amp": P(rng.uniform(3, 9)),
                "freq": rng.uniform(0.6, 1.6), "ph": rng.uniform(0, 6.28),
            })

    def draw(self, frame, t):
        t += self.off
        span = self.H + 80
        for it in self.items:
            sp = self.sprites[it["size"]]
            y = (it["y"] + it["speed"] * t) % span - 40
            x = it["x"] + it["amp"] * math.sin(t * it["freq"] + it["ph"])
            frame.paste(sp, (int(x - sp.width / 2), int(y - sp.height / 2)), sp)


class TreeGlow:
    """Baubles that twinkle: a soft glow behind each one."""

    def __init__(self, ornaments, P, t_offset=0.0, seed=17):
        rng = random.Random(seed)
        self.R, self.off = P(8), t_offset
        self.items = [(x, y, c, rng.uniform(0, 6.28), rng.uniform(1.8, 3.8)) for x, y, c in ornaments]
        self.cache = {}

    def _glow(self, color, lvl):
        key = (color, lvl)
        if key not in self.cache:
            self.cache[key] = scaled_alpha(radial_glow(self.R, color, peak=0.8), GLOW_LEVELS[lvl])
        return self.cache[key]

    def draw(self, frame, t):
        t += self.off
        for x, y, color, ph, sp in self.items:
            lvl = max(0, min(4, int(round(2 + 2 * math.sin(t * sp + ph)))))
            if lvl < 2:
                continue
            g = self._glow(color, lvl)
            frame.paste(g, (int(x - self.R), int(y - self.R)), g)


# ---------------------------------------------------------------- everything together

class ChristmasDecor:
    """Builds the painted background for one theme and the animated layers for each scene."""

    def __init__(self, W, H, P, theme, cfg):
        self.W, self.H, self.P, self.t, self.cfg = W, H, P, theme, cfg
        self.base = None
        self.lights = None
        self.ground = None

    def paint_background(self):
        W, H, P, t, cfg = self.W, self.H, self.P, self.t, self.cfg
        img = gradient_background(W, H, t["bg_top"], t["bg_bottom"])
        wm = cfg.get("watermark", {})
        mark = str(t.get("watermark", "snowflake"))
        if wm.get("enabled", True):
            if mark == "snowflake":
                paint_snowflake(img, W / 2, H * 0.52, W * 0.62, t["mandala"], wm.get("alpha", 0.12))
            elif mark:
                paint_year_text(img, W / 2, H * 0.52, mark, W * 0.62, t["mandala"], wm.get("alpha", 0.10) * 0.65)

        band = P(7)
        b = cfg.get("border", {})
        stripes = bool(b.get("candy", True)) and tuple(t["band"]) != tuple(t["band2"])
        paint_border(img, band, t["band"], t["band2"], stripes)
        d = ImageDraw.Draw(img)
        inset = P(12)
        d.rounded_rectangle((inset, inset, W - inset - 1, H - inset - 1), radius=P(7),
                            outline=t["frame_line"], width=max(2, P(1.4)))

        sl = cfg.get("string_lights", {})
        if sl.get("enabled", True):
            self.lights = StringLights(W, P, t["bulbs"], t["wire"], sl.get("swags", 3), sl.get("bulbs_per_swag", 6))
            self.lights.paint(img)

        gr = cfg.get("ground", {})
        if gr.get("enabled", True):
            style = t.get("ground", "trees")
            if style == "skyline":
                self.ground = Skyline(W, H, P, t, gr.get("base_y", 626))
            else:
                self.ground = GroundTrees(W, H, P, t, gr.get("trees", 4), gr.get("base_y", 626))
            self.ground.paint(img)
        self.base = img
        return img

    def bursts(self, scene):
        """[(start, x_px, y_px, radius_px, palette), ...] for 'question' or 'answer'."""
        fw = self.cfg.get("fireworks", {})
        if not fw.get("enabled", True) or not self.t.get("fireworks_on", False):
            return []
        out = []
        pals = self.t["fireworks"]
        for entry in fw.get(scene, []):
            start, x, y, r = entry[:4]
            idx = int(entry[4]) if len(entry) > 4 else 0
            out.append((float(start), self.P(x), self.P(y), self.P(r), pals[idx % len(pals)]))
        return out

    def layers(self, scene, t_offset=0.0):
        """(behind, front): animated layers behind the text and cards, and layers drawn on top of everything."""
        behind, front = [], []
        tw = self.cfg.get("twinkles", {})
        if tw.get("enabled", True):
            behind.append(Twinkles(self.base, self.P, tw.get("count", 28), color=self.t["text"], t_offset=t_offset))
        if self.lights is not None:
            behind.append(BulbGlow(self.lights, t_offset))
        if isinstance(self.ground, GroundTrees) and self.ground.ornaments:
            behind.append(TreeGlow(self.ground.ornaments, self.P, t_offset))
        sn = self.cfg.get("snow", {})
        if sn.get("enabled", True):
            behind.append(Snowfall(self.W, self.H, self.P, sn.get("count", 70), t_offset=t_offset))
        fw = self.cfg.get("fireworks", {})
        bursts = self.bursts(scene)
        if bursts:
            on_top = scene == "answer" and fw.get("answer_in_front", True)
            opacity = fw.get("answer_opacity", 0.85) if scene == "answer" else fw.get("question_opacity", 0.75)
            (front if on_top else behind).append(Fireworks(self.P, bursts, fw.get("particles", 72), opacity))
        return behind, front


DiwaliDecor = ChristmasDecor   # the generator is built on the Diwali one and looks for this name
