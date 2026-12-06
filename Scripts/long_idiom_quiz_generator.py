#!/usr/bin/env python3
"""Long-form 16:9 YouTube video: "Idiom Quiz Show" (about 4-5 minutes, 1920x1080).

One video =  hook  ->  agenda  ->  N rounds  ->  recap  ->  comment challenge  ->  outro.
Each round alternates between two quiz types and then teaches the idiom properly:

    ROUND banner -> QUIZ (3 options + countdown) -> REVEAL (confetti, meaning) ->
    EXAMPLE (karaoke sentence + "your turn, say it") -> FUN FACT (origin)

Besides the MP4 it writes everything you need to publish:
    <name>.mp4            the video
    <name>_thumbnail.jpg  1280x720 thumbnail
    <name>_youtube.txt    title, description with chapter timestamps, tags
    <name>.srt            captions (upload to YouTube)
    <name>_timeline.json  scene timings

Usage (from the project folder):
    python Scripts/long_idiom_quiz_generator.py --preview            # PNG stills only, fast
    python Scripts/long_idiom_quiz_generator.py --tts                # full render with edge-tts voice
    python Scripts/long_idiom_quiz_generator.py --input Input/Idioms/idioms.csv --rounds 6 --max-minutes 5

CSV columns: idiom, meaning, example, origin   (optional: wrong_a, wrong_b = your own wrong meanings)
Needs: pillow, numpy, ffmpeg (and edge-tts for --tts). Uses fonts/, branding/ and Audio/General from the project.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import wave
from datetime import datetime

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
try:
    import tts_helper
except Exception:  # noqa
    tts_helper = None

W, H = 1920, 1080
SR = 44100
PAD = 40  # shadow padding around card sprites

# ----------------------------------------------------------------------------- look
C = dict(
    white=(255, 255, 255), ink=(20, 24, 56), yellow=(255, 210, 63), green=(55, 214, 122), red=(255, 59, 78),
    blue=(79, 115, 255), orange=(255, 138, 43), pink=(255, 93, 143), cyan=(95, 212, 255), glass=(10, 14, 40),
)
OPT_COL = [C["blue"], C["orange"], C["pink"]]
THEMES = {
    "night": ((9, 14, 48), (27, 44, 120), (95, 212, 255)),
    "plum": ((28, 12, 62), (86, 30, 150), (255, 93, 143)),
    "ocean": ((5, 32, 44), (10, 104, 120), (255, 210, 63)),
    "sunset": ((40, 12, 34), (150, 46, 70), (255, 210, 63)),
    "ink": ((8, 10, 28), (24, 30, 72), (55, 214, 122)),
}
ROUND_THEMES = ["night", "plum", "ocean"]
FONT_FILES = {"xb": "Poppins-ExtraBold.ttf", "b": "Poppins-Bold.ttf", "bebas": "BebasNeue-Regular.ttf"}
_FONTS = {}
_FONT_DIR = [os.path.join(ROOT, "fonts")]


def font(name, size):
    key = (name, int(size))
    if key not in _FONTS:
        path = os.path.join(_FONT_DIR[0], FONT_FILES[name])
        try:
            _FONTS[key] = ImageFont.truetype(path, int(size))
        except OSError:
            _FONTS[key] = ImageFont.truetype("DejaVuSans-Bold.ttf", int(size))
    return _FONTS[key]


# ----------------------------------------------------------------------------- easing / sprites
def ease_out(p):
    return 1 - (1 - min(1.0, max(0.0, p))) ** 3


def ease_back(p):
    p = min(1.0, max(0.0, p)) - 1
    return 1 + 2.70158 * p ** 3 + 1.70158 * p ** 2


def with_alpha(img, a):
    if a >= 0.999:
        return img
    out = img.copy()
    out.putalpha(img.getchannel("A").point(lambda v: int(v * a)))
    return out


def blank(w, h):
    return Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))


def card(w, h, fill, r=34, border=None, bw=0, shadow=True, glow=None):
    """Rounded card with soft shadow. Returns a sprite padded by PAD on every side."""
    img = blank(w + 2 * PAD, h + 2 * PAD)
    if shadow:
        sh = blank(w + 2 * PAD, h + 2 * PAD)
        ImageDraw.Draw(sh).rounded_rectangle((PAD, PAD + 10, PAD + w, PAD + h + 10), r, fill=(0, 0, 0, 120))
        img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(16)))
    if glow:
        g = blank(w + 2 * PAD, h + 2 * PAD)
        ImageDraw.Draw(g).rounded_rectangle((PAD - 6, PAD - 6, PAD + w + 6, PAD + h + 6), r + 6, fill=glow + (190,))
        img.alpha_composite(g.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((PAD, PAD, PAD + w, PAD + h), r, fill=fill, outline=border, width=bw)
    return img


def spaced(draw, xy, text, fnt, fill, spacing=3, anchor="l"):
    x, y = xy
    widths = [fnt.getlength(ch) + spacing for ch in text]
    total = sum(widths) - spacing
    if anchor == "m":
        x -= total / 2
    for ch, wd in zip(text, widths):
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += wd
    return total


def pill(text, fnt, fg, bg, px=34, py=12, spacing=3, outline=None):
    tmp = ImageDraw.Draw(blank(10, 10))
    tw = sum(fnt.getlength(ch) + spacing for ch in text) - spacing
    asc, desc = fnt.getmetrics()
    w, h = int(tw + 2 * px), int(asc + desc + 2 * py)
    img = blank(w + 8, h + 8)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 4, 4 + w, 4 + h), h // 2, fill=bg, outline=outline, width=3 if outline else 0)
    spaced(d, (4 + px, 4 + py - 2), text, fnt, fg, spacing)
    return img


def circle_badge(letter, col, size=84):
    ss = 3
    img = blank(size * ss, size * ss)
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, size * ss - 1, size * ss - 1), fill=col)
    d.ellipse((size * ss * 0.06, size * ss * 0.06, size * ss * 0.94, size * ss * 0.94), outline=(255, 255, 255, 110), width=ss * 2)
    img = img.resize((size, size), Image.LANCZOS)
    f = font("xb", int(size * 0.56))
    ImageDraw.Draw(img).text((size / 2, size / 2 + 3), letter, font=f, fill=C["white"], anchor="mm")
    return img


# ----------------------------------------------------------------------------- rich text (*stars* = highlight)
def parse_rich(text):
    words, hl = [], False
    for i, seg in enumerate(str(text).split("*")):
        if i:
            hl = not hl
        for w in seg.split():
            words.append((w, hl))
    return words


def strip_stars(text):
    return re.sub(r"\s+", " ", str(text).replace("*", "")).strip()


def layout_words(words, fnt, max_w):
    space = fnt.getlength(" ")
    lines, cur, cw = [], [], 0.0
    for idx, (w, hl) in enumerate(words):
        ww = fnt.getlength(w)
        if cur and cw + space + ww > max_w:
            lines.append(cur)
            cur, cw = [], 0.0
        x = cw + (space if cur else 0)
        cur.append((idx, w, hl, x, ww))
        cw = x + ww
    if cur:
        lines.append(cur)
    return lines


def fit_rich(text, name, max_w, max_h, start, minimum=22, gap=1.22):
    words = parse_rich(text) if not isinstance(text, list) else text
    size = start
    while True:
        f = font(name, size)
        lines = layout_words(words, f, max_w)
        asc, desc = f.getmetrics()
        lh = (asc + desc) * gap
        if len(lines) * lh <= max_h or size <= minimum:
            return f, lines, lh, words
        size -= 2


def draw_rich(draw, lines, x, y, fnt, lh, fg, hl_fg, hl_bg, align="left", box_w=None, state=None, dim=(255, 255, 255, 110), cur_bg=None, pad=8):
    """state: None (static) or callable idx -> 'done' | 'cur' | 'todo' for karaoke."""
    for li, line in enumerate(lines):
        lw = line[-1][3] + line[-1][4]
        ox = x
        if align == "center" and box_w:
            ox = x + (box_w - lw) / 2
        yy = y + li * lh
        sts = [state(w[0]) if state else "done" for w in line]
        if hl_bg is not None:                                   # one rounded box per highlighted phrase
            i = 0
            while i < len(line):
                if line[i][2] and sts[i] != "todo":
                    j = i
                    while j + 1 < len(line) and line[j + 1][2] and sts[j + 1] != "todo":
                        j += 1
                    draw.rounded_rectangle((ox + line[i][3] - pad, yy + 4, ox + line[j][3] + line[j][4] + pad, yy + lh - 4), 16, fill=hl_bg)
                    i = j + 1
                else:
                    i += 1
        for (idx, w, hl, wx, ww), st in zip(line, sts):
            col = fg
            if hl and hl_fg is not None:
                col = hl_fg
            if st == "todo":
                col = dim
            if st == "cur" and cur_bg:
                draw.rounded_rectangle((ox + wx - pad, yy + 2, ox + wx + ww + pad, yy + lh - 2), 14, fill=cur_bg)
                col = C["ink"]
            elif hl and hl_bg is not None and st != "todo":
                col = C["ink"]
            draw.text((ox + wx, yy), w, font=fnt, fill=col)


def rich_sprite(text, name, max_w, max_h, start, fg=C["white"], hl_fg=None, hl_bg=None, align="left", minimum=22):
    fnt, lines, lh, _ = fit_rich(text, name, max_w, max_h, start, minimum)
    img = blank(max_w + 40, int(len(lines) * lh) + 30)
    draw_rich(ImageDraw.Draw(img), lines, 20, 8, fnt, lh, fg, hl_fg, hl_bg, align=align, box_w=max_w)
    return img


# ----------------------------------------------------------------------------- backgrounds / HUD
_BG = {}
_LOGO = {}


def background(theme):
    if theme in _BG:
        return _BG[theme]
    top, bot, glow = THEMES[theme]
    ys = np.linspace(0, 1, H)[:, None]
    xs = np.linspace(0, 1, W)[None, :]
    t = np.clip(ys * 0.85 + xs * 0.15, 0, 1)
    arr = np.zeros((H, W, 3), dtype=np.float32)
    for k in range(3):
        arr[:, :, k] = top[k] + (bot[k] - top[k]) * t
    gx, gy = 0.82, 0.12                                   # soft light in the top-right corner
    dist = np.sqrt(((xs - gx) * 1.6) ** 2 + (ys - gy) ** 2)
    g = np.clip(1 - dist / 0.9, 0, 1) ** 2 * 0.55
    for k in range(3):
        arr[:, :, k] = arr[:, :, k] * (1 - g) + glow[k] * g
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    deco = blank(W, H)
    d = ImageDraw.Draw(deco)
    for x in range(40, W, 64):                            # dot grid
        for y in range(120, H - 90, 64):
            d.ellipse((x, y, x + 4, y + 4), fill=(255, 255, 255, 22))
    d.ellipse((-260, 560, 380, 1200), outline=(255, 255, 255, 26), width=6)
    d.ellipse((1500, -300, 2260, 460), outline=(255, 255, 255, 22), width=6)
    d.polygon([(1380, H), (1700, H), (1920, 760), (1920, 560)], fill=(255, 255, 255, 12))
    img.alpha_composite(deco)
    _BG[theme] = img
    return img


def logo(height):
    if height not in _LOGO:
        img = None
        path = os.path.join(ROOT, "branding", "English_Made_Playful_animated.webp")
        try:
            im = Image.open(path)
            best, best_score = None, -1
            for fi in range(getattr(im, "n_frames", 1)):
                im.seek(fi)
                fr = im.convert("RGBA")
                score = int(np.asarray(fr.getchannel("A"), dtype=np.uint8).astype(np.int64).sum())
                if score > best_score:
                    best, best_score = fr.copy(), score
            img = best
        except Exception:  # noqa
            img = None
        if img is None:
            img = blank(height, height)
            ImageDraw.Draw(img).ellipse((0, 0, height - 1, height - 1), fill=C["yellow"])
        r = height / img.height
        _LOGO[height] = img.resize((max(1, int(img.width * r)), height), Image.LANCZOS)
    return _LOGO[height]


def play_icon(size, fg, bg):
    ss = 3
    img = blank(size * ss, size * ss)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, size * ss * 0.12, size * ss - 1, size * ss * 0.88), size * ss * 0.22, fill=bg)
    cx, cy, r = size * ss / 2, size * ss / 2, size * ss * 0.2
    d.polygon([(cx - r * 0.7, cy - r), (cx - r * 0.7, cy + r), (cx + r * 1.1, cy)], fill=fg)
    return img.resize((size, size), Image.LANCZOS)


_HUD = {}


def hud(round_idx, total_rounds, brand, show_pills=True):
    key = (round_idx, total_rounds, brand, show_pills)
    if key in _HUD:
        return _HUD[key]
    img = blank(W, H)
    d = ImageDraw.Draw(img)
    lg = logo(70)
    img.alpha_composite(lg, (40, 18))
    d.text((40 + lg.width + 16, 53), brand.upper(), font=font("bebas", 40), fill=C["white"], anchor="lm")
    if show_pills and total_rounds:
        pw, gap = 58, 14
        total_w = total_rounds * pw + (total_rounds - 1) * gap
        x = (W - total_w) / 2 + 60
        for i in range(total_rounds):
            if round_idx is not None and i < round_idx:
                col = C["green"] + (255,)
            elif i == round_idx:
                col = C["yellow"] + (255,)
                d.rounded_rectangle((x - 5, 33, x + pw + 5, 59), 13, fill=C["yellow"] + (70,))
            else:
                col = (255, 255, 255, 60)
            d.rounded_rectangle((x, 38, x + pw, 54), 8, fill=col)
            x += pw + gap
        if round_idx is not None:
            d.text((W - 60, 53), f"ROUND {round_idx + 1}/{total_rounds}", font=font("bebas", 44), fill=C["yellow"], anchor="rm")
    d.rectangle((0, H - 76, W, H), fill=(5, 8, 26, 175))
    img.alpha_composite(play_icon(52, C["white"], C["red"]), (40, H - 64))
    spaced(d, (108, H - 62), "SUBSCRIBE  FOR A NEW ENGLISH LESSON EVERY DAY", font("b", 28), C["white"], 2)
    tag = "LIKE   COMMENT   SHARE"
    tw = sum(font("b", 28).getlength(c) + 2 for c in tag)
    spaced(d, (W - 40 - tw, H - 62), tag, font("b", 28), C["yellow"], 2)
    _HUD[key] = img
    return img


# ----------------------------------------------------------------------------- scenes
class Layer:
    def __init__(self, img, x, y, t0, kind, dur, t1):
        self.img, self.x, self.y, self.t0, self.kind, self.dur, self.t1 = img, x, y, t0, kind, dur, t1


class Dyn:
    def __init__(self, fn, t0, t1):
        self.fn, self.t0, self.t1 = fn, t0, t1


class Scene:
    def __init__(self, name, theme, round_idx=None, total_rounds=0, brand="English Made Playful", pills=True, chapter=None):
        self.name, self.theme, self.round_idx, self.total_rounds = name, theme, round_idx, total_rounds
        self.brand, self.pills, self.chapter = brand, pills, chapter
        self.layers, self.dyns, self.audio, self.captions = [], [], [], []
        self.dur = 0.0
        self._bg = None
        self.start = 0.0

    def add(self, img, x, y, t0=0.0, kind="rise", dur=0.45, t1=None):
        self.layers.append(Layer(img, x, y, t0, kind, dur, t1))

    def card_add(self, img, x, y, t0=0.0, kind="rise", dur=0.45, t1=None):  # x,y = top-left of the card body
        self.add(img, x - PAD, y - PAD, t0, kind, dur, t1)

    def dyn(self, fn, t0, t1):
        self.dyns.append(Dyn(fn, t0, t1))

    def sfx(self, t, kind, **kw):
        self.audio.append(dict(t=t, kind=kind, **kw))

    def voice(self, t, text, line):
        """line = dict(dur, samples) from the Voice cache."""
        self.audio.append(dict(t=t, kind="voice", samples=line["samples"], dur=line["dur"]))
        self.captions.append((t, t + line["dur"], strip_stars(text)))

    def bg(self):
        if self._bg is None:
            b = background(self.theme).copy()
            b.alpha_composite(hud(self.round_idx, self.total_rounds, self.brand, self.pills))
            self._bg = b
        return self._bg

    def bounds(self):
        pts = set()
        for L in self.layers:
            pts.update([L.t0, L.t0 + (0 if L.kind == "none" else L.dur)])
            if L.t1 is not None:
                pts.add(L.t1)
        for D in self.dyns:
            pts.update([D.t0, D.t1])
        return sorted(pts)

    def state_key(self, t):
        for L in self.layers:
            if L.kind != "none" and L.t0 <= t < L.t0 + L.dur:
                return None
        for D in self.dyns:
            if D.t0 <= t < D.t1:
                return None
        return sum(1 for b in self.bounds() if b <= t)

    def render(self, t):
        f = self.bg().copy()
        for L in self.layers:
            if t < L.t0 or (L.t1 is not None and t >= L.t1):
                continue
            p = 1.0 if L.kind == "none" else min(1.0, (t - L.t0) / max(0.01, L.dur))
            img, x, y = L.img, L.x, L.y
            if L.kind == "rise":
                y += int((1 - ease_out(p)) * 46)
                img = with_alpha(img, min(1.0, p * 2.0))
            elif L.kind == "pop":
                s = 0.72 + 0.28 * ease_back(p)
                nw, nh = max(1, int(img.width * s)), max(1, int(img.height * s))
                img = img.resize((nw, nh), Image.BILINEAR)
                x += (L.img.width - nw) // 2
                y += (L.img.height - nh) // 2
                img = with_alpha(img, min(1.0, p * 2.5))
            elif L.kind == "slide":
                x -= int((1 - ease_out(p)) * 520)
                img = with_alpha(img, min(1.0, p * 2.0))
            elif L.kind == "drop":
                y -= int((1 - ease_out(p)) * 70)
                img = with_alpha(img, min(1.0, p * 2.0))
            elif L.kind == "fade":
                img = with_alpha(img, p)
            f.paste(img, (int(x), int(y)), img)
        for D in self.dyns:
            if t >= D.t0:
                D.fn(f, t)
        return f


# ----------------------------------------------------------------------------- dynamic pieces
_RING = {}


def ring_sprite(r, width, frac, col):
    key = (r, width, round(frac * 90), col)
    if key in _RING:
        return _RING[key]
    ss = 3
    size = (2 * r + 2 * width) * ss
    img = blank(size, size)
    d = ImageDraw.Draw(img)
    box = (width * ss, width * ss, size - width * ss, size - width * ss)
    d.ellipse(box, fill=(10, 14, 40, 170), outline=(255, 255, 255, 60), width=width * ss)
    if frac > 0.003:
        d.arc(box, -90, -90 + 360 * frac, fill=col + (255,), width=width * ss)
    img = img.resize((size // ss, size // ss), Image.LANCZOS)
    if len(_RING) > 600:
        _RING.clear()
    _RING[key] = img
    return img


def countdown_dyn(cx, cy, t0, secs, r=74):
    def fn(f, t):
        rem = max(0.0, secs - (t - t0))
        if t < t0:
            return
        frac = rem / secs
        col = C["green"] if rem > 2 else (C["yellow"] if rem > 1 else C["red"])
        s = ring_sprite(r, 12, frac, col)
        f.paste(s, (int(cx - s.width / 2), int(cy - s.height / 2)), s)
        n = str(max(1, math.ceil(rem))) if rem > 0 else "0"
        pulse = 1 + 0.12 * max(0.0, 1 - ((rem % 1.0) / 0.25)) if rem > 0 else 1
        ImageDraw.Draw(f).text((cx, cy + 4), n, font=font("xb", int(78 * pulse)), fill=C["white"], anchor="mm")
    return fn


def confetti_dyn(cx, cy, t0, seed=1, n=70, life=1.8):
    rng = random.Random(seed)
    cols = [C["yellow"], C["pink"], C["cyan"], C["green"], C["orange"], C["white"]]
    parts = []
    for _ in range(n):
        ang = rng.uniform(-math.pi, 0)
        sp = rng.uniform(350, 980)
        parts.append((math.cos(ang) * sp, math.sin(ang) * sp, rng.choice(cols), rng.randint(8, 16), rng.uniform(0, 6.28)))

    def fn(f, t):
        a = t - t0
        if a < 0 or a > life:
            return
        d = ImageDraw.Draw(f)
        for vx, vy, col, sz, ph in parts:
            x = cx + vx * a * 0.9
            y = cy + vy * a + 0.5 * 1500 * a * a
            if y > H - 80:
                continue
            w2 = sz * (0.4 + 0.6 * abs(math.cos(ph + a * 9)))
            d.rectangle((x - w2, y - sz / 2, x + w2, y + sz / 2), fill=col)
    return fn


def bar_dyn(x, y, w, h, t0, t1, col, label_img=None):
    def fn(f, t):
        if t < t0:
            return
        p = min(1.0, (t - t0) / max(0.01, t1 - t0))
        track = blank(w, h)
        ImageDraw.Draw(track).rounded_rectangle((0, 0, w - 1, h - 1), h // 2, fill=(255, 255, 255, 70))
        f.paste(track, (x, y), track)
        d = ImageDraw.Draw(f)
        if p > 0.01:
            d.rounded_rectangle((x, y, x + max(h, w * p), y + h), h // 2, fill=col)
    return fn


def karaoke_dyn(lines, fnt, lh, x, y, box_w, times, align="center", fg=C["white"], dim=(118, 126, 168)):
    """times: per-word (start, end) in scene time."""
    def state_at(t):
        def st(idx):
            s, e = times[idx]
            if t >= e:
                return "done"
            if t >= s:
                return "cur"
            return "todo"
        return st

    def fn(f, t):
        draw_rich(ImageDraw.Draw(f), lines, x, y, fnt, lh, fg, C["yellow"], None, align=align, box_w=box_w, state=state_at(t),
                  dim=dim, cur_bg=C["yellow"])
    return fn


def word_times(words, start, dur):
    weights = [len(w) + 2.0 for w, _ in words]
    tot = sum(weights)
    out, t = [], start
    for wt in weights:
        d = dur * wt / tot
        out.append((t, t + d))
        t += d
    return out


# ----------------------------------------------------------------------------- audio
def tone(buf, t, freq, length, vol, decay=9.0):
    i = int(t * SR)
    n = int(length * SR)
    if i < 0 or i >= len(buf) or n <= 0:
        return
    k = np.arange(n) / SR
    s = np.sin(2 * np.pi * freq * k) * np.exp(-decay * k) * vol
    e = min(len(buf), i + n)
    buf[i:e] += s[: e - i]


def ding(buf, t, vol):
    tone(buf, t, 1046.5, 0.7, vol * 0.7, 5)
    tone(buf, t + 0.08, 1568.0, 0.8, vol * 0.55, 5)
    tone(buf, t + 0.16, 2093.0, 0.9, vol * 0.35, 6)


def whoosh(buf, t, length, vol, rising=True):
    n = int(length * SR)
    i = int(t * SR)
    if i < 0 or i + n > len(buf):
        return
    rng = np.random.default_rng(int(t * 1000) % 99991)
    noise = rng.standard_normal(n)
    k = np.arange(n) / n
    cutoff = (0.05 + 0.5 * (k if rising else 1 - k) ** 2)
    out = np.zeros(n)
    y = 0.0
    for j in range(n):                                       # one-pole low-pass with a moving cutoff
        y += cutoff[j] * (noise[j] - y)
        out[j] = y
    env = np.sin(np.pi * k) ** 1.5
    buf[i:i + n] += out * env * vol * 2.2


def riser(buf, t, length, f0, f1, vol):
    n = int(length * SR)
    i = int(t * SR)
    if i < 0 or i + n > len(buf):
        return
    k = np.arange(n) / n
    freq = f0 + (f1 - f0) * k ** 2
    phase = 2 * np.pi * np.cumsum(freq) / SR
    buf[i:i + n] += np.sin(phase) * (k ** 1.5) * vol


def decode(path):
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype="<f4").astype(np.float64)


def trim_silence(x, thr=0.012, keep=0.06):
    idx = np.where(np.abs(x) > thr)[0]
    if len(idx) == 0:
        return x
    a = max(0, idx[0] - int(0.02 * SR))
    b = min(len(x), idx[-1] + int(keep * SR))
    return x[a:b]


class Voice:
    """Gives each spoken line a duration (and samples when a voice is available)."""

    def __init__(self, mode, rate, config):
        self.mode = mode          # tts | standin | none
        self.cache = {}
        self.settings = None
        self.failed = 0
        if mode == "tts" and tts_helper:
            s = tts_helper.settings(config, "long_idioms")
            s["rate"] = rate
            self.settings = tts_helper.for_video(s)

    @staticmethod
    def estimate(text):
        words = re.findall(r"[\w']+", text)
        pauses = len(re.findall(r"[,;:]", text)) * 0.18 + len(re.findall(r"[.?!]", text)) * 0.3
        return 0.35 + len(words) * 0.36 + pauses

    def line(self, text):
        text = strip_stars(text)
        if text in self.cache:
            return self.cache[text]
        samples, dur = None, self.estimate(text)
        if self.mode == "tts" and self.settings is not None:
            path = tts_helper.speak(text, self.settings)
            if path:
                try:
                    samples = trim_silence(decode(path))
                    dur = len(samples) / SR
                except Exception as err:  # noqa
                    print("   could not read voice file:", err)
            if samples is None:
                self.failed += 1
        elif self.mode == "standin":
            n = int(dur * SR)
            rng = np.random.default_rng(abs(hash(text)) % 10 ** 6)
            k = np.arange(n) / SR
            env = np.clip(np.sin(2 * np.pi * 4.3 * k) + 0.4, 0, 1) * np.minimum(1, np.minimum(k, dur - k) * 20)
            samples = np.convolve(rng.standard_normal(n), np.ones(6) / 6, mode="same") * env * 0.35
        self.cache[text] = dict(samples=samples, dur=dur)
        return self.cache[text]


def pick_music(config, seed):
    folder = (config.get("audio") or {}).get("music_dir", "Audio/General")
    folder = folder if os.path.isabs(folder) else os.path.join(ROOT, folder)
    files = [os.path.join(folder, n) for n in sorted(os.listdir(folder))] if os.path.isdir(folder) else []
    files = [f for f in files if f.lower().endswith((".mp3", ".wav", ".m4a", ".ogg", ".flac"))]
    return random.Random(seed).choice(files) if files else None


def build_audio(scenes, total, config, seed, out_path):
    buf = np.zeros(int((total + 1.0) * SR))
    voice_clips = []
    for sc in scenes:
        for ev in sc.audio:
            t = sc.start + ev["t"]
            k = ev["kind"]
            if k == "voice":
                if ev["samples"] is not None:
                    s = ev["samples"]
                    peak = float(np.max(np.abs(s))) or 1.0
                    s = s * (0.85 / peak) if peak > 0.85 else s
                    i = int(t * SR)
                    e = min(len(buf), i + len(s))
                    buf[i:e] += s[: e - i]
                    voice_clips.append((t, len(s)))
            elif k == "tick":
                tone(buf, t, ev.get("hz", 1700), 0.05, 0.22, 110)
            elif k == "beep":
                tone(buf, t, ev.get("hz", 740), 0.2, 0.3, 14)
            elif k == "pop":
                tone(buf, t, 520, 0.08, 0.16, 40)
            elif k == "ding":
                ding(buf, t, 0.5)
            elif k == "whoosh":
                whoosh(buf, t, ev.get("len", 0.5), 0.12, ev.get("rising", True))
            elif k == "riser":
                riser(buf, t, ev["len"], 220, 880, 0.10)
            elif k == "bell":
                tone(buf, t, 880, 0.5, 0.28, 6)
                tone(buf, t + 0.1, 1320, 0.5, 0.2, 6)
    music = pick_music(config, seed)
    if music:
        try:
            m = decode(music)
            m = m / (np.max(np.abs(m)) or 1.0)
            reps = int(math.ceil(len(buf) / len(m)))
            m = np.tile(m, reps)[: len(buf)]
            fade_in, fade_out = int(1.5 * SR), int(3.0 * SR)
            m[:fade_in] *= np.linspace(0, 1, fade_in)
            m[-fade_out:] *= np.linspace(1, 0, fade_out)
            env = np.ones(len(buf))
            for st, ln in voice_clips:
                a = max(0, int((st - 0.12) * SR))
                b = min(len(buf), int(st * SR + ln + 0.25 * SR))
                env[a:b] = 0.42
            kk = int(0.15 * SR)
            env = np.convolve(env, np.ones(kk) / kk, mode="same")
            gain = float((config.get("audio") or {}).get("music_volume", 0.8)) * 0.17
            buf += m * env * gain
            print("Music:", os.path.basename(music))
        except Exception as err:  # noqa
            print("Note: music skipped:", err)
    else:
        print("Note: no music files found in Audio/General.")
    peak = float(np.max(np.abs(buf))) or 1.0
    if peak > 0.95:
        buf *= 0.95 / peak
    pcm = (np.clip(buf, -1, 1) * 32767).astype("<i2")
    with wave.open(out_path, "wb") as h:
        h.setnchannels(1)
        h.setsampwidth(2)
        h.setframerate(SR)
        h.writeframes(pcm.tobytes())


# ----------------------------------------------------------------------------- content
FALLBACK_MEANINGS = [
    "To feel extremely happy and excited", "To make a serious mistake without realising", "To become very angry very quickly",
    "To spend money carelessly on unnecessary things", "To finish something just before the deadline",
]
FALLBACK_IDIOMS = ["Break the ice", "Hit the nail on the head", "Under the weather", "Spill the beans", "Once in a blue moon"]


def read_rows(path, limit_rows, start):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh)]
    rows = [r for r in rows if r.get("idiom") and r.get("meaning")]
    rows = [r for r in rows if r.get("status", "").lower() not in ("done", "used", "hold")] or rows
    return rows[start:start + limit_rows] if limit_rows else rows[start:]


def find_idiom(sentence, idiom):
    m = re.search(re.escape(idiom.strip().rstrip(".")), sentence, re.I)
    return m


def make_questions(rows, seed):
    rng = random.Random(seed)
    letters = []
    while len(letters) < len(rows):
        chunk = ["A", "B", "C"]
        rng.shuffle(chunk)
        letters += chunk
    out = []
    for i, r in enumerate(rows):
        others = [x for j, x in enumerate(rows) if j != i]
        m = find_idiom(r.get("example", ""), r["idiom"])
        qtype = "blank" if (i % 2 == 1 and m) else "meaning"
        if qtype == "meaning":
            wrong = [r.get("wrong_a"), r.get("wrong_b")]
            wrong = [w for w in wrong if w]
            pool = [o["meaning"] for o in others if o["meaning"] != r["meaning"]]
            rng.shuffle(pool)
            for w in pool + FALLBACK_MEANINGS:
                if len(wrong) >= 2:
                    break
                if w not in wrong and w != r["meaning"]:
                    wrong.append(w)
            correct = r["meaning"]
        else:
            pool = [o["idiom"] for o in others if o["idiom"].lower() != r["idiom"].lower()]
            rng.shuffle(pool)
            wrong = []
            for w in pool + FALLBACK_IDIOMS:
                if len(wrong) >= 2:
                    break
                if w not in wrong and w.lower() != r["idiom"].lower():
                    wrong.append(w)
            correct = r["idiom"]
        pos = "ABC".index(letters[i])
        options = wrong[:2]
        options.insert(pos, correct)
        out.append(dict(row=r, type=qtype, options=options, answer=pos, match=m))
    return out


def example_rich(q):
    ex = q["row"].get("example", "")
    m = q["match"]
    if m:
        return ex[:m.start()] + "*" + ex[m.start():m.end()] + "*" + ex[m.end():]
    return ex


def blank_text(q):
    ex, m = q["row"]["example"], q["match"]
    return ex[:m.start()] + "__________" + ex[m.end():]


def spoken_blank(q):
    ex, m = q["row"]["example"], q["match"]
    return ex[:m.start()] + "blank" + ex[m.end():]


# ----------------------------------------------------------------------------- scene builders
def option_cards(q, reveal, x0=105, y0=388, cw=540, ch=360, gap=45, small=False):
    """Returns list of (sprite, x, y) for the three option cards."""
    res = []
    for i, text in enumerate(q["options"]):
        correct = i == q["answer"]
        if reveal and correct:
            fill, border, bw, glow = (232, 255, 240), C["green"], 8, C["green"]
        else:
            fill, border, bw, glow = (255, 255, 255), None, 0, None
        sp = card(cw, ch, fill, 34, border, bw, glow=glow)
        d = ImageDraw.Draw(sp)
        sp.alpha_composite(circle_badge("ABC"[i], C["green"] if reveal and correct else OPT_COL[i], 84), (PAD + 26, PAD + 24))
        name = "xb" if q["type"] == "blank" else "b"
        start = 64 if q["type"] == "blank" else 38
        f, lines, lh, _ = fit_rich(text, name, cw - 70, ch - 140 if q["type"] == "meaning" else ch - 150, start, 24)
        yy = PAD + 126 if q["type"] == "meaning" else PAD + 108 + ((ch - 140) - len(lines) * lh) / 2
        for li, line in enumerate(lines):
            lw = line[-1][3] + line[-1][4]
            ox = PAD + (cw - lw) / 2 if q["type"] == "blank" else PAD + 36
            for idx, w, hl, wx, ww in line:
                d.text((ox + wx, yy + li * lh), w, font=f, fill=C["ink"])
        if reveal and correct:
            cx, cy = PAD + cw - 70, PAD + 62
            d.ellipse((cx - 34, cy - 34, cx + 34, cy + 34), fill=C["green"])
            d.line((cx - 16, cy + 2, cx - 4, cy + 15, cx + 18, cy - 14), fill=C["white"], width=9, joint="curve")
        if reveal and not correct:
            sp = with_alpha(sp, 0.34)
        res.append((sp, x0 + i * (cw + gap), y0))
    return res


def build_round(n, total, q, voice, brand, rng, with_fact=True, read_options=False):
    theme = ROUND_THEMES[n % len(ROUND_THEMES)]
    r = q["row"]
    idiom = r["idiom"]
    scenes = []
    # ---------------------------------------------------------------- banner
    s = Scene(f"round{n + 1}_banner", theme, n, total, brand, chapter=f"Round {n + 1}: {idiom}")
    opening = ["Round {n}!", "Next up, round {n}!", "Round {n}. Get ready!", "Round {n}. Here we go!"][min(n, 3)] if n < total - 1 else "Final round!"
    line = voice.line(opening.format(n=n + 1))
    s.dur = max(1.9, line["dur"] + 0.7)
    tag = "WHAT DOES IT MEAN?" if q["type"] == "meaning" else "COMPLETE THE SENTENCE"
    big = blank(900, 360)
    d = ImageDraw.Draw(big)
    label = "FINAL ROUND" if n == total - 1 else f"ROUND {n + 1}"
    d.text((450, 170), label, font=font("bebas", 230), fill=C["white"], anchor="mm", stroke_width=6, stroke_fill=(0, 0, 0, 90))
    s.add(big, (W - 900) // 2, 270, 0.05, "pop", 0.5)
    s.add(pill(tag, font("b", 44), C["ink"], C["yellow"], 50, 16, 4), (W - pill(tag, font("b", 44), C["ink"], C["yellow"], 50, 16, 4).width) // 2, 620, 0.35, "rise", 0.4)
    s.sfx(0.0, "whoosh", len=0.5)
    s.voice(0.25, opening.format(n=n + 1), line)
    scenes.append(s)

    # ---------------------------------------------------------------- question
    s = Scene(f"round{n + 1}_quiz", theme, n, total, brand)
    cur = 0.3
    hdr = "WHAT DOES THIS IDIOM MEAN?" if q["type"] == "meaning" else "COMPLETE THE SENTENCE"
    hp = pill(hdr, font("b", 36), C["ink"], C["yellow"], 44, 12, 4)
    s.add(hp, (W - hp.width) // 2, 118, 0.05, "drop", 0.4)
    if q["type"] == "meaning":
        ip = rich_sprite(idiom, "xb", 1560, 150, 118, C["white"], align="center", minimum=60)
        s.add(ip, (W - ip.width) // 2, 202, 0.15, "pop", 0.5)
        qline = voice.line(f"What does {idiom} mean?")
        s.voice(cur, f"What does {idiom} mean?", qline)
    else:
        st = blank_text(q)
        sp = rich_sprite(st, "xb", 1560, 160, 64, C["white"], align="center", minimum=36)
        s.add(sp, (W - sp.width) // 2, 198, 0.15, "pop", 0.5)
        qline = voice.line("Complete the sentence. " + spoken_blank(q))
        s.voice(cur, "Complete the sentence. " + spoken_blank(q), qline)
    cur += qline["dur"] + 0.25
    cards = option_cards(q, False)
    read_opts = read_options or q["type"] == "blank"
    for i, (sp, x, y) in enumerate(cards):
        s.add(sp, x - PAD, y - PAD, cur, "pop", 0.4)
        s.sfx(cur, "pop")
        if read_opts:
            spoken = f"{'ABC'[i]}. {q['options'][i]}"
            ln = voice.line(spoken)
            s.voice(cur + 0.05, spoken, ln)
            cur += ln["dur"] + 0.3
        else:
            cur += 0.3
    if not read_opts:
        pk = voice.line("Pick A, B, or C!")
        s.voice(cur + 0.1, "Pick A, B, or C!", pk)
        cur += pk["dur"] + 0.2
    cd0 = cur + 0.1
    secs = 5
    think = pill("THINK FAST!", font("bebas", 54), C["white"], (255, 255, 255, 40), 36, 4, 4)
    s.add(think, 520, 877, cd0 - 0.1, "fade", 0.3)
    s.add(pill("ANSWER BEFORE THE TIMER ENDS", font("b", 26), C["white"], (255, 255, 255, 0), 8, 4, 3), 1070, 893, cd0 - 0.1, "fade", 0.3)
    s.dyn(countdown_dyn(W // 2, 926, cd0, secs), cd0, cd0 + secs)
    s.sfx(cd0, "riser", len=secs)
    for k in range(secs):
        s.sfx(cd0 + k, "beep", hz=[660, 740, 830, 880, 988][k])
        s.sfx(cd0 + k + 0.5, "tick")
    s.dur = cd0 + secs + 0.25
    scenes.append(s)

    # ---------------------------------------------------------------- reveal
    s = Scene(f"round{n + 1}_reveal", theme, n, total, brand)
    s.add(pill("THE ANSWER", font("b", 36), C["ink"], C["green"], 44, 12, 4), (W - pill("THE ANSWER", font("b", 36), C["ink"], C["green"], 44, 12, 4).width) // 2, 118, 0.0, "none")
    if q["type"] == "meaning":
        ip = rich_sprite(idiom, "xb", 1560, 150, 118, C["white"], align="center", minimum=60)
        s.add(ip, (W - ip.width) // 2, 202, 0.0, "none")
    else:
        filled = example_rich(q)
        sp = rich_sprite(filled, "xb", 1560, 160, 64, C["white"], hl_fg=C["ink"], hl_bg=C["green"], align="center", minimum=36)
        s.add(sp, (W - sp.width) // 2, 198, 0.0, "none")
    for i, (sp, x, y) in enumerate(option_cards(q, True)):
        s.add(sp, x - PAD, y - PAD, 0.0, "pop" if i == q["answer"] else "none", 0.45)
    letter = "ABC"[q["answer"]]
    spoken = f"That's {letter}! {idiom} means: {r['meaning']}" if q["type"] == "meaning" else f"That's {letter}! {idiom} means: {r['meaning']}"
    ln = voice.line(spoken)
    panel_w = 1710
    panel = card(panel_w, 150, C["glass"] + (235,), 30, border=C["green"], bw=4)
    pd = ImageDraw.Draw(panel)
    pd.text((PAD + 36, PAD + 30), "MEANING", font=font("bebas", 38), fill=C["green"])
    mt = rich_sprite(f"*{idiom}* = {r['meaning']}", "b", panel_w - 80, 86, 44, C["white"], hl_fg=C["yellow"], minimum=26)
    panel.alpha_composite(mt, (PAD + 22, PAD + 62))
    s.card_add(panel, 105, 775, 0.35, "rise", 0.5)
    s.dyn(confetti_dyn(W // 2, 560, 0.0, seed=n * 7 + 3), 0.0, 1.8)
    s.sfx(0.0, "ding")
    s.voice(0.5, spoken, ln)
    s.dur = max(0.5 + ln["dur"] + 0.6, 2.8)
    scenes.append(s)

    # ---------------------------------------------------------------- example + your turn
    ex = example_rich(q) or f"*{idiom}*"
    s = Scene(f"round{n + 1}_example", theme, n, total, brand)
    lead = voice.line("For example.")
    exline = voice.line(ex)
    s.add(pill("EXAMPLE", font("b", 36), C["ink"], C["cyan"], 44, 12, 4), (W - pill("EXAMPLE", font("b", 36), C["ink"], C["cyan"], 44, 12, 4).width) // 2, 130, 0.05, "drop", 0.4)
    bw_, bh_ = 1620, 380
    s.card_add(card(bw_, bh_, C["glass"] + (225,), 40, border=(255, 255, 255, 50), bw=3), (W - bw_) // 2, 230, 0.05, "rise", 0.45)
    fnt, lines, lh, words = fit_rich(ex, "xb", bw_ - 140, bh_ - 80, 70, 36)
    block_h = len(lines) * lh
    t_start = 0.35 + lead["dur"] + 0.15
    times = word_times(words, t_start, exline["dur"])
    s.dyn(karaoke_dyn(lines, fnt, lh, (W - bw_) // 2 + 70, 230 + (bh_ - block_h) / 2, bw_ - 140, times), 0.2, t_start + exline["dur"] + 0.05)
    s.voice(0.35, "For example.", lead)
    s.voice(t_start, ex, exline)
    your = dict(dur=0.0, samples=None)
    y0 = t_start + exline["dur"] + 0.3
    turn = card(1100, 150, C["yellow"] + (255,), 36)
    td = ImageDraw.Draw(turn)
    ms = 3
    mic = blank(60 * ms, 90 * ms)
    md = ImageDraw.Draw(mic)
    md.rounded_rectangle((18 * ms, 0, 42 * ms, 54 * ms), 12 * ms, fill=C["ink"])
    md.arc((8 * ms, 20 * ms, 52 * ms, 70 * ms), 0, 180, fill=C["ink"], width=5 * ms)
    md.line((30 * ms, 70 * ms, 30 * ms, 86 * ms), fill=C["ink"], width=5 * ms)
    mic = mic.resize((60, 90), Image.LANCZOS)
    turn.alpha_composite(mic, (PAD + 30, PAD + 30))
    td.text((PAD + 120, PAD + 78), "YOUR TURN: SAY IT OUT LOUD", font=font("bebas", 76), fill=C["ink"], anchor="lm")
    s.card_add(turn, (W - 1100) // 2, 680, y0, "pop", 0.4)
    rep = max(3.0, exline["dur"] + 0.6)
    s.dyn(bar_dyn((W - 900) // 2, 880, 900, 22, y0 + your["dur"] + 0.1, y0 + your["dur"] + 0.1 + rep, C["green"]), y0 + your["dur"] + 0.1, y0 + your["dur"] + 0.1 + rep)
    s.sfx(y0 + your["dur"] + 0.05, "bell")
    s.dur = y0 + your["dur"] + 0.1 + rep + 0.3
    scenes.append(s)

    # ---------------------------------------------------------------- fun fact
    origin = r.get("origin", "")
    if with_fact and origin and len(origin) <= 220:
        s = Scene(f"round{n + 1}_fact", theme, n, total, brand)
        ln = voice.line("Fun fact. " + origin)
        s.add(pill("FUN FACT", font("b", 36), C["ink"], C["pink"], 44, 12, 4), (W - pill("FUN FACT", font("b", 36), C["ink"], C["pink"], 44, 12, 4).width) // 2, 130, 0.05, "drop", 0.4)
        fw, fh = 1500, 420
        s.card_add(card(fw, fh, (255, 255, 255, 255), 44), (W - fw) // 2, 250, 0.05, "rise", 0.5)
        bulb = blank(150, 150)
        bd = ImageDraw.Draw(bulb)
        bd.ellipse((35, 10, 115, 90), fill=C["yellow"])
        bd.rounded_rectangle((52, 88, 98, 120), 8, fill=(180, 190, 215))
        bd.rounded_rectangle((58, 122, 92, 134), 6, fill=(150, 160, 190))
        for a in range(-60, 61, 40):
            x1 = 75 + 62 * math.sin(math.radians(a)) * 1.2
            y1 = 50 - 62 * math.cos(math.radians(a)) * 0.9
            bd.line((75 + 44 * math.sin(math.radians(a)), 50 - 44 * math.cos(math.radians(a)), x1, y1), fill=C["yellow"], width=6)
        s.add(bulb, (W - fw) // 2 + 40, 300, 0.3, "pop", 0.5)
        ot = rich_sprite(origin, "b", fw - 330, fh - 90, 48, C["ink"], minimum=26)
        s.add(ot, (W - fw) // 2 + 250, 250 + (fh - ot.height) // 2, 0.3, "rise", 0.5)
        s.voice(0.45, "Fun fact. " + origin, ln)
        s.sfx(0.05, "whoosh", len=0.4)
        s.dur = 0.45 + ln["dur"] + 0.7
        scenes.append(s)
    return scenes


def build_hook(total_rounds, voice, brand, topic):
    s = Scene("hook", "sunset", None, total_rounds, brand, pills=False, chapter="Intro")
    text = f"Can you score {total_rounds} out of {total_rounds} on these English idioms? Let's find out!"
    ln = voice.line(text)
    s.dur = max(6.0, ln["dur"] + 1.0)
    a = blank(1500, 220)
    ImageDraw.Draw(a).text((750, 110), "CAN YOU SCORE", font=font("bebas", 200), fill=C["white"], anchor="mm", stroke_width=6, stroke_fill=(0, 0, 0, 100))
    s.add(a, (W - 1500) // 2, 140, 0.1, "drop", 0.5)
    b = blank(1500, 420)
    ImageDraw.Draw(b).text((750, 210), f"{total_rounds}/{total_rounds}?", font=font("bebas", 420), fill=C["yellow"], anchor="mm", stroke_width=10, stroke_fill=(70, 20, 30, 220))
    s.add(b, (W - 1500) // 2, 330, 0.35, "pop", 0.55)
    sub = pill(topic.upper(), font("b", 44), C["ink"], C["white"], 54, 16, 4)
    s.add(sub, (W - sub.width) // 2, 800, 0.75, "rise", 0.5)
    chips = ["MEANINGS", "FILL THE BLANK", "SPEAKING PRACTICE"]
    x = 0
    sprites = [pill(c, font("b", 30), C["white"], (255, 255, 255, 45), 30, 10, 3, outline=(255, 255, 255, 120)) for c in chips]
    total_w = sum(p.width for p in sprites) + 24 * (len(sprites) - 1)
    x = (W - total_w) // 2
    for i, p in enumerate(sprites):
        s.add(p, x, 900, 1.0 + 0.15 * i, "rise", 0.4)
        x += p.width + 24
    s.sfx(0.0, "whoosh", len=0.6)
    s.sfx(0.35, "ding")
    s.voice(0.4, text, ln)
    return s


def build_agenda(questions, voice, brand):
    total = len(questions)
    s = Scene("agenda", "ink", None, total, brand, pills=False, chapter="How it works")
    text = "Pause, think, and answer before the timer ends. Ready?"
    ln = voice.line(text)
    s.dur = max(6.0, ln["dur"] + 1.6)
    t = rich_sprite("HOW IT WORKS", "bebas", 900, 140, 130, C["white"])
    s.add(t, 130, 150, 0.05, "slide", 0.5)
    steps = [("1", "Read the idiom or sentence", C["blue"]), ("2", "Pick A, B or C before the timer ends", C["orange"]),
             ("3", "Learn the meaning, example and fun fact", C["pink"]), ("4", "Say the sentence out loud", C["green"])]
    for i, (num, txt, col) in enumerate(steps):
        y = 330 + i * 150
        row = card(1000, 120, C["glass"] + (220,), 30, border=(255, 255, 255, 50), bw=2)
        rd = ImageDraw.Draw(row)
        row.alpha_composite(circle_badge(num, col, 80), (PAD + 22, PAD + 20))
        rd.text((PAD + 130, PAD + 62), txt, font=font("b", 36), fill=C["white"], anchor="lm")
        s.card_add(row, 130, y, 0.3 + 0.18 * i, "slide", 0.45)
    side = blank(520, 640)
    sd = ImageDraw.Draw(side)
    sd.text((260, 90), f"{total}", font=font("bebas", 400), fill=C["yellow"], anchor="mm")
    sd.text((260, 270), "ROUNDS", font=font("bebas", 120), fill=C["white"], anchor="mm")
    sd.text((260, 380), "2 QUIZ TYPES", font=font("bebas", 64), fill=C["cyan"], anchor="mm")
    sd.text((260, 450), "1 SCORE TO BEAT", font=font("bebas", 64), fill=C["pink"], anchor="mm")
    s.add(side, 1180, 300, 0.5, "pop", 0.6)
    s.sfx(0.1, "whoosh", len=0.45)
    s.voice(0.5, text, ln)
    return s


def build_recap(questions, voice, brand):
    total = len(questions)
    s = Scene("recap", "night", None, total, brand, pills=False, chapter="Quick recap")
    head = voice.line("Quick recap. Say each idiom with me!")
    s.add(pill("QUICK RECAP", font("b", 40), C["ink"], C["yellow"], 50, 14, 4), (W - pill("QUICK RECAP", font("b", 40), C["ink"], C["yellow"], 50, 14, 4).width) // 2, 118, 0.05, "drop", 0.4)
    s.voice(0.3, "Quick recap. Say each idiom with me!", head)
    cols = 3 if total > 4 else 2
    rows = int(math.ceil(total / cols))
    gap = 36
    cw = 540 if cols == 3 else 700
    ch = 350 if rows <= 2 else 230
    total_w = cols * cw + (cols - 1) * gap
    x0 = (W - total_w) // 2
    y0 = 210
    cur = 0.3 + head["dur"] + 0.2
    for i, q in enumerate(questions):
        r = q["row"]
        col, row_i = i % cols, i // cols
        cx = x0 + col * (cw + gap)
        cy = y0 + row_i * (ch + gap)
        sp = card(cw, ch, (255, 255, 255, 255), 34)
        sp.alpha_composite(circle_badge(str(i + 1), OPT_COL[i % 3], 72), (PAD + 22, PAD + 20))
        it = rich_sprite(r["idiom"], "xb", cw - 150, 90, 46, C["ink"], minimum=24)
        sp.alpha_composite(it, (PAD + 100, PAD + 16))
        mt = rich_sprite(r["meaning"], "b", cw - 60, ch - 140, 30, (70, 76, 110), minimum=20)
        sp.alpha_composite(mt, (PAD + 18, PAD + 118))
        ln = voice.line(f"{r['idiom']}.")
        s.card_add(sp, cx, cy, cur, "pop", 0.4)
        s.sfx(cur, "pop")
        s.voice(cur + 0.05, f"{r['idiom']}.", ln)
        cur += ln["dur"] + 0.55
    s.sfx(0.0, "whoosh", len=0.45)
    s.dur = cur + 0.8
    return s


def build_cta(questions, voice, brand):
    total = len(questions)
    s = Scene("cta", "plum", None, total, brand, pills=False, chapter="Your score and challenge")
    text = f"How many did you get right? Comment your score out of {total}. And tell me which idiom was new to you!"
    ln = voice.line(text)
    s.dur = max(8.0, ln["dur"] + 1.4)
    t = blank(1000, 520)
    d = ImageDraw.Draw(t)
    d.text((0, 20), "COMMENT", font=font("bebas", 150), fill=C["yellow"], stroke_width=4, stroke_fill=(0, 0, 0, 90))
    d.text((0, 175), "YOUR SCORE", font=font("bebas", 150), fill=C["white"], stroke_width=4, stroke_fill=(0, 0, 0, 90))
    d.text((0, 335), f"OUT OF {total}!", font=font("bebas", 150), fill=C["cyan"], stroke_width=4, stroke_fill=(0, 0, 0, 90))
    s.add(t, 130, 200, 0.1, "slide", 0.55)
    s.add(pill("WHICH IDIOM WAS NEW TO YOU?", font("b", 34), C["ink"], C["white"], 40, 12, 3), 130, 790, 0.7, "rise", 0.45)
    s.add(pill("WRITE YOUR OWN SENTENCE BELOW", font("b", 34), C["ink"], C["yellow"], 40, 12, 3), 130, 880, 0.9, "rise", 0.45)
    lst = card(640, 120 + 76 * total, C["glass"] + (225,), 34, border=(255, 255, 255, 50), bw=2)
    ld = ImageDraw.Draw(lst)
    ld.text((PAD + 36, PAD + 30), "TODAY'S IDIOMS", font=font("bebas", 46), fill=C["yellow"])
    for i, q in enumerate(questions):
        yy = PAD + 100 + 76 * i
        lst.alpha_composite(circle_badge(str(i + 1), OPT_COL[i % 3], 56), (PAD + 30, yy))
        f, lines, lh, _ = fit_rich(q["row"]["idiom"], "b", 480, 60, 34, 22)
        ld.text((PAD + 106, yy + 28), strip_stars(q["row"]["idiom"]), font=f, fill=C["white"], anchor="lm")
    s.card_add(lst, 1150, 190, 0.5, "pop", 0.55)
    s.voice(0.5, text, ln)
    s.sfx(0.1, "whoosh", len=0.45)
    return s


def build_outro(total, voice, brand, next_text, handles):
    s = Scene("outro", "sunset", None, total, brand, pills=False, chapter="Subscribe")
    text = "Subscribe for a new English lesson every day. See you in the next one!"
    ln = voice.line(text)
    s.dur = max(7.0, ln["dur"] + 1.4)
    lg = logo(300)
    s.add(lg, (W - lg.width) // 2, 130, 0.1, "pop", 0.6)
    t = blank(1700, 150)
    ImageDraw.Draw(t).text((850, 75), "SUBSCRIBE FOR A NEW LESSON EVERY DAY", font=font("bebas", 120), fill=C["white"], anchor="mm", stroke_width=5, stroke_fill=(0, 0, 0, 90))
    s.add(t, (W - 1700) // 2, 460, 0.4, "rise", 0.5)
    chips = [("YouTube", C["red"]), ("Instagram", C["pink"]), ("Facebook", C["blue"])]
    sprites = []
    for name, col in chips:
        txt = handles.get(name.lower(), name)
        sprites.append(pill(txt, font("b", 36), C["white"], col, 44, 14, 2))
    total_w = sum(p.width for p in sprites) + 28 * (len(sprites) - 1)
    x = (W - total_w) // 2
    for i, p in enumerate(sprites):
        s.add(p, x, 650, 0.8 + 0.15 * i, "pop", 0.4)
        x += p.width + 28
    nx = pill("NEXT VIDEO: " + next_text.upper(), font("b", 34), C["ink"], C["yellow"], 46, 14, 3)
    s.add(nx, (W - nx.width) // 2, 800, 1.3, "rise", 0.5)
    s.voice(0.5, text, ln)
    s.sfx(0.1, "whoosh", len=0.5)
    s.sfx(0.8, "bell")
    return s


# ----------------------------------------------------------------------------- publishing files
def fmt_ts(sec):
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def srt_ts(sec):
    ms = int(round(sec * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(scenes, path):
    entries = []
    for sc in scenes:
        for a, b, text in sc.captions:
            entries.append((sc.start + a, sc.start + b, text))
    entries.sort()
    with open(path, "w", encoding="utf-8") as fh:
        for i, (a, b, text) in enumerate(entries, 1):
            fh.write(f"{i}\n{srt_ts(a)} --> {srt_ts(b)}\n{text}\n\n")


def chapters(scenes):
    out = []
    for sc in scenes:
        if sc.chapter:
            out.append((sc.start, sc.chapter))
    out[0] = (0.0, out[0][1])
    return out


def write_youtube(questions, scenes, total, path, cfg, brand):
    n = len(questions)
    title = cfg.get("title") or f"{n} English Idioms You MUST Know (Quiz Challenge) | Can You Score {n}/{n}?"
    lines = [title[:100], "", "DESCRIPTION", "-----------"]
    lines.append(f"Can you score {n}/{n}? Test your English with {n} everyday idioms. In every round you get a quiz, the meaning, an example sentence "
                 "to say out loud, and a fun fact about where the idiom comes from.")
    lines += ["", "CHAPTERS"]
    for t, name in chapters(scenes):
        lines.append(f"{fmt_ts(t)} {name}")
    lines += ["", "IDIOMS IN THIS VIDEO"]
    for i, q in enumerate(questions, 1):
        lines.append(f"{i}. {q['row']['idiom']} = {q['row']['meaning']}")
    lines += ["", "Comment your score and one sentence with your favourite idiom. I reply to the best ones!",
              f"Subscribe to {brand} for a new English lesson every day.", "",
              "#english #idioms #learnenglish #englishquiz #spokenenglish", "",
              "TAGS", ", ".join(["english idioms", "idioms quiz", "english quiz", "learn english", "spoken english", "english speaking practice",
                                  "common idioms", "english vocabulary", "idioms with meaning", "english for beginners"] +
                                 [q["row"]["idiom"].lower() for q in questions]),
              "", "Upload tips: Category = Education. Not made for kids. Upload the .srt under Subtitles, and use the thumbnail file."]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def make_thumbnail(questions, path, brand):
    n = len(questions)
    tw, th = 1280, 720
    sx = tw / W
    bg = background("sunset").resize((tw, th), Image.LANCZOS)
    img = bg.convert("RGBA")
    ov = blank(tw, th)
    ImageDraw.Draw(ov).polygon([(700, 0), (tw, 0), (tw, th), (560, th)], fill=(255, 255, 255, 22))
    img.alpha_composite(ov)
    d = ImageDraw.Draw(img)
    d.text((60, 70), f"{n} IDIOMS", font=font("bebas", 250), fill=C["yellow"], stroke_width=8, stroke_fill=(60, 14, 30))
    d.text((60, 300), "YOU MUST KNOW", font=font("bebas", 120), fill=C["white"], stroke_width=6, stroke_fill=(60, 14, 30))
    pl = pill(f"CAN YOU GET {n}/{n}?", font("xb", 56), C["white"], C["red"], 40, 16, 3)
    img.alpha_composite(pl, (56, 470))
    q = questions[0]
    cw = 470
    cd = card(cw, 430, (255, 255, 255, 255), 36)
    cdd = ImageDraw.Draw(cd)
    cdd.text((PAD + cw / 2, PAD + 70), "WHAT DOES IT MEAN?", font=font("b", 30), fill=(90, 96, 130), anchor="mm")
    f, lines, lh, _ = fit_rich(q["row"]["idiom"], "xb", cw - 60, 130, 70, 34)
    for li, line in enumerate(lines):
        lw = line[-1][3] + line[-1][4]
        for idx, w, hl, wx, ww in line:
            cdd.text((PAD + (cw - lw) / 2 + wx, PAD + 110 + li * lh), w, font=f, fill=C["ink"])
    for i in range(3):
        y = PAD + 250 + i * 54
        cdd.rounded_rectangle((PAD + 34, y, PAD + cw - 34, y + 40), 20, fill=OPT_COL[i] + (255,))
        cdd.text((PAD + 56, y + 21), "ABC"[i], font=font("xb", 26), fill=C["white"], anchor="lm")
    rot = cd.rotate(-6, resample=Image.BICUBIC, expand=True)
    img.alpha_composite(rot, (tw - rot.width - 20, 90))
    lg = logo(88)
    img.alpha_composite(lg, (tw - lg.width - 36, th - lg.height - 28))
    img.convert("RGB").save(path, quality=90)


def montage(frames, path, cols=3, tw=640):
    th = tw * 9 // 16
    rows = int(math.ceil(len(frames) / cols))
    sheet = Image.new("RGB", (cols * tw, rows * th), (20, 20, 20))
    for i, im in enumerate(frames):
        sheet.paste(im.convert("RGB").resize((tw, th), Image.LANCZOS), ((i % cols) * tw, (i // cols) * th))
    sheet.save(path)


# ----------------------------------------------------------------------------- main
def settled_time(sc):
    t = 0.0
    for L in sc.layers:
        t = max(t, L.t0 + (0 if L.kind == "none" else L.dur))
    return min(sc.dur - 0.05, t + 0.1)


def main():
    ap = argparse.ArgumentParser(description="Long-form 16:9 idiom quiz video for YouTube.")
    ap.add_argument("--input", default=os.path.join(ROOT, "Input", "Idioms", "idioms.csv"))
    ap.add_argument("--output", default=os.path.join(ROOT, "Output", "Long"))
    ap.add_argument("--rounds", type=int, default=6, help="Number of idioms (default 6)")
    ap.add_argument("--start", type=int, default=0, help="Skip this many rows of the CSV")
    ap.add_argument("--max-minutes", type=float, default=5.0, help="Drop rounds until the video fits (0 = no limit)")
    ap.add_argument("--tts", action="store_true", help="Use edge-tts voice (needs internet the first time; cached afterwards)")
    ap.add_argument("--voice", choices=["tts", "standin", "none"], default=None, help="standin = placeholder noise, only for testing the mix")
    ap.add_argument("--rate", default="+0%", help="Voice speed, e.g. -5%% or +10%%")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--preview", action="store_true", help="Write PNG stills + contact sheet, no video")
    ap.add_argument("--plan", action="store_true", help="Print the timeline and stop")
    ap.add_argument("--no-facts", action="store_true")
    ap.add_argument("--read-options", action="store_true", help="Also read the three meanings aloud in meaning rounds (slower, longer video)")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    ap.add_argument("--name", default=None)
    args = ap.parse_args()

    config = {}
    if os.path.isfile(args.config):
        with open(args.config, encoding="utf-8") as fh:
            config = json.load(fh)
    if config.get("fonts_dir"):
        d = config["fonts_dir"]
        _FONT_DIR[0] = d if os.path.isabs(d) else os.path.join(ROOT, d)
    cfg = config.get("long_idioms", {}) or {}
    brand = cfg.get("brand", "English Made Playful")
    next_text = cfg.get("next_video", "6 more idioms you need")
    handles = cfg.get("handles", {}) or {}
    topic = cfg.get("topic", "Everyday English idioms")

    rows = read_rows(args.input, args.rounds, args.start)
    if len(rows) < 3:
        sys.exit(f"Need at least 3 idioms with a meaning in {args.input} (found {len(rows)}).")
    seed = args.seed if args.seed is not None else int(hashlib.sha1(("|".join(r["idiom"] for r in rows)).encode()).hexdigest()[:8], 16)
    questions = make_questions(rows, seed)

    mode = args.voice or ("tts" if args.tts else "none")
    voice = Voice(mode, args.rate, config)
    if mode == "tts" and tts_helper is None:
        print("Note: tts_helper.py not found, continuing without voice.")
    rng = random.Random(seed)

    def assemble(qs):
        total_r = len(qs)
        scenes = [build_hook(total_r, voice, brand, topic), build_agenda(qs, voice, brand)]
        for i, q in enumerate(qs):
            scenes += build_round(i, total_r, q, voice, brand, rng, not args.no_facts, args.read_options)
        scenes += [build_recap(qs, voice, brand), build_cta(qs, voice, brand), build_outro(total_r, voice, brand, next_text, handles)]
        t = 0.0
        for sc in scenes:
            sc.start = t
            t += sc.dur
        return scenes, t

    scenes, total = assemble(questions)
    while args.max_minutes and total > args.max_minutes * 60 and len(questions) > 3:
        questions = questions[:-1]
        scenes, total = assemble(questions)
        print(f"Too long, dropped a round -> {len(questions)} rounds, {total / 60:.2f} min")
    if mode == "tts" and voice.failed:
        print(f"Note: {voice.failed} voice line(s) could not be made (is edge-tts installed? python -m pip install edge-tts). Using estimated timing for those.")

    print(f"\n{len(questions)} rounds, {len(scenes)} scenes, {total:.1f} s ({total / 60:.2f} min), voice={mode}")
    for sc in scenes:
        print(f"  {fmt_ts(sc.start):>5}  {sc.dur:5.1f}s  {sc.name}")
    if args.plan:
        return

    os.makedirs(args.output, exist_ok=True)
    name = args.name or "long_idioms_" + datetime.now().strftime("%Y%m%d")
    base = os.path.join(args.output, name)

    if args.preview:
        frames = []
        for i, sc in enumerate(scenes):
            t1 = settled_time(sc)
            im = sc.render(t1)
            im.convert("RGB").save(f"{base}_preview_{i:02d}_{sc.name}.png")
            frames.append(im)
            if sc.name.endswith("_quiz"):
                mid = sc.dur - 3.0
                sc.render(mid).convert("RGB").save(f"{base}_preview_{i:02d}_{sc.name}_countdown.png")
            if sc.name.endswith("_example"):
                sc.render(sc.dur - 2.5).convert("RGB").save(f"{base}_preview_{i:02d}_{sc.name}_yourturn.png")
        montage(frames, base + "_preview_sheet.png")
        make_thumbnail(questions, base + "_thumbnail.jpg", brand)
        print("Previews written to", args.output)
        return

    make_thumbnail(questions, base + "_thumbnail.jpg", brand)
    write_srt(scenes, base + ".srt")
    write_youtube(questions, scenes, total, base + "_youtube.txt", cfg, brand)
    with open(base + "_timeline.json", "w", encoding="utf-8") as fh:
        json.dump([dict(name=s.name, start=round(s.start, 2), dur=round(s.dur, 2)) for s in scenes], fh, indent=1)

    wav = base + ".tmp.wav"
    print("Building audio...")
    build_audio(scenes, total, config, seed, wav)

    fps = args.fps
    nframes = int(round(total * fps))
    out = base + ".mp4"
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
           "-i", wav, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-profile:v", "high",
           "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart", "-shortest", out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t_begin = time.time()
    last_key, last_bytes = None, None
    si = 0
    try:
        for fi in range(nframes):
            gt = fi / fps
            while si < len(scenes) - 1 and gt >= scenes[si].start + scenes[si].dur:
                si += 1
            sc = scenes[si]
            t = min(gt - sc.start, sc.dur - 0.001)
            sk = sc.state_key(t)
            key = None if sk is None else (si, sk, int(gt))
            if key is not None and key == last_key:
                data = last_bytes
            else:
                frame = sc.render(t)
                d = ImageDraw.Draw(frame)                              # thin progress bar along the very top
                d.rectangle((0, 0, int(W * int(gt) / total), 6), fill=C["yellow"])
                data = frame.convert("RGB").tobytes()
                last_key, last_bytes = key, data
            proc.stdin.write(data)
            if fi % (fps * 10) == 0 and fi:
                el = time.time() - t_begin
                eta = el / fi * (nframes - fi)
                print(f"  {fi / nframes * 100:4.0f}%  elapsed {el:4.0f}s  about {eta:4.0f}s left")
        proc.stdin.close()
        proc.wait()
    except BrokenPipeError:
        sys.exit("ffmpeg stopped unexpectedly. Check that ffmpeg is installed and on PATH.")
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass
    print(f"\nDone in {time.time() - t_begin:.0f}s: {out}")
    print("Also written:", base + "_thumbnail.jpg,", base + ".srt,", base + "_youtube.txt")


if __name__ == "__main__":
    main()
