"""
Diwali Shorts Generator
Creates 9:16 (1080x1920) Diwali English-quiz videos with a festive look: a night sky, fairy lights,
diyas with flickering flames, fireworks (with sound) and sparkles. All decorations are drawn with code
(diwali_decor.py), and you can add your own animated GIF / WebP / PNG decorations in config.json.

Keep english_short_generator.py and diwali_decor.py in the same folder as this script.

Flow of each video (about 12.5 seconds):
  1. Question    - title, sentence with a blank, options A/B/C slide in, 3-2-1 counter, fireworks
  2. Explanation - correct answer, a "WHY?" card, follow line, bigger fireworks

CONTENT (same columns as the English quiz; use a new tab in your Google Sheet, or a CSV):
    question, option_a, option_b, option_c, correct_option, explanation, example (optional)
    correct_option is A, B or C.  Wrap a word in *stars* to highlight it.
    Options may be written plain ("goes") or with a label ("B. goes"); both work.

WHERE THE DATA COMES FROM (first match wins)
    --input file-or-url          the file or sheet link you give on the command line
    diwali.sheet_url             a Google Sheets link in config.json (share it as "Anyone with the link: Viewer")
    diwali.csv_fallback          Input/Diwali/diwali_quiz.csv  (also used if the sheet cannot be reached)

THEMES: config.json -> "diwali" -> "themes" is a list of looks (colours of sky, cards, frame, bulbs,
firework colours). "theme_mode": "cycle" goes through them in order, "random" picks one per video.

Run:
    python diwali_short_generator.py
    python diwali_short_generator.py --preview               PNG stills only (fast, to check the look)
    python diwali_short_generator.py --limit 3               only the first 3 rows
    python diwali_short_generator.py --theme royal-magenta   use one theme for every video
    python diwali_short_generator.py --theme-start 2         cycle begins at the 3rd theme
    python diwali_short_generator.py --input diwali.csv --output videos_diwali
"""
import argparse
import copy
import math
import os
import random
import re
import subprocess
import sys
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
for candidate in (HERE, os.path.abspath(os.path.join(HERE, "..")), PROJECT_ROOT):
    if candidate and candidate not in sys.path:
        sys.path.insert(0, candidate)
try:
    import english_short_generator as eg
except ImportError:
    raise SystemExit("english_short_generator.py could not be found. Make sure it is in the project Scripts folder.")
try:
    import diwali_decor as dd
except ImportError:
    raise SystemExit("diwali_decor.py could not be found. Make sure it is in the project Scripts/diwali folder.")

Image, ImageDraw = eg.Image, eg.ImageDraw

DEFAULT_THEME = {
    "name": "midnight-gold",
    "bg_top": [22, 9, 56], "bg_bottom": [78, 16, 92],
    "text": [255, 241, 208],
    "card_fill": [48, 16, 80], "card_outline": [255, 196, 60],
    "accent": [255, 180, 36], "ink": [40, 12, 58],
    "correct": [14, 150, 104], "correct_text": [255, 255, 255],
    "band": [255, 150, 20], "frame_line": [255, 214, 110],
    "mandala": [255, 196, 60], "wire": [170, 138, 80],
    "diya_body": [214, 96, 30], "diya_gold": [255, 208, 90],
    "bulbs": [[255, 196, 60], [255, 96, 170], [255, 140, 40], [120, 214, 255], [170, 255, 140]],
    "fireworks": [
        [[255, 214, 102], [255, 240, 180]],
        [[255, 138, 40], [255, 200, 90]],
        [[255, 92, 170], [255, 170, 214]],
        [[170, 140, 255], [236, 222, 255]],
    ],
}

DIWALI_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": "Input/Diwali/diwali_quiz.csv",
    "cache_file": "Testing/diwali_sheet_cache.csv",
    "title": "DIWALI QUIZ",
    "instruction": "Choose the correct word",
    "answer_label": "ANSWER",
    "why_label": "WHY?",
    "follow_title": "FOLLOW US",
    "durations": [6.5, 7.0],
    "countdown_start": 5.0,
    "theme_mode": "cycle",
    "themes": [DEFAULT_THEME],
    "decor": {
        "mandala": {"enabled": True, "alpha": 0.13},
        "string_lights": {"enabled": True, "swags": 3, "bulbs_per_swag": 6},
        "diyas": {"enabled": True, "count": 5, "size": 42, "base_y": 620},
        "twinkles": {"enabled": True, "count": 38},
        "fireworks": {
            "enabled": True, "particles": 72, "question_opacity": 0.75, "answer_opacity": 0.85,
            "answer_in_front": True,
            "question": [[0.7, 62, 168, 62, 0], [1.9, 300, 205, 58, 2], [3.3, 180, 160, 70, 1], [4.4, 62, 215, 54, 3],
                         [4.9, 300, 165, 56, 0]],
            "answer": [[0.15, 180, 435, 90, 0], [0.8, 50, 105, 56, 2], [1.2, 312, 118, 56, 1], [2.5, 180, 425, 84, 3],
                       [3.6, 58, 425, 62, 1], [4.2, 302, 420, 62, 0], [5.0, 180, 435, 80, 2]],
        },
        "assets": [],
    },
    "sounds": {
        "fireworks": False, "chime": False, "clock_ticks": True, "clock_tick_volume": 0.08,
        "digit_tone_volume": 0.8, "transition_voice": False,
        "effects_volume": 0.18, "option_blips": False, "riser": False,
        "music": {"enabled": True, "folder": "Audio/Diwali", "count": 1, "volume": 0.18, "crossfade": 1.2,
                  "fade_in": 0.4, "fade_out": 1.2, "random_start": False, "shuffle": True,
                  "extensions": [".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"]},
    },
}

COLOR_KEYS = ["bg_top", "bg_bottom", "text", "card_fill", "card_outline", "accent", "ink", "correct",
              "correct_text", "band", "frame_line", "mandala", "wire", "diya_body", "diya_gold"]

TIMELINE = {"bursts": [], "durations": [6.0, 6.5]}


def P(v):
    return eg.P(v)


def conf():
    return eg.CONFIG["diwali"]


def resolve_audio_cfg(section=None):
    section = section or conf()
    base = dict(eg.CONFIG.get("audio", {})) if isinstance(eg.CONFIG, dict) else {}
    override = section.get("audio", {}) if isinstance(section, dict) else {}
    merged = base.copy()
    merged.update(override)
    return merged


def resolve_sound_cfg(section=None):
    section = section or conf()
    base = dict(eg.CONFIG.get("sounds", {})) if isinstance(eg.CONFIG, dict) else {}
    override = section.get("sounds", {}) if isinstance(section, dict) else {}
    merged = base.copy()
    merged.update(override)
    return merged


def resolve_theme(raw):
    t = copy.deepcopy(DEFAULT_THEME)
    t.update(raw or {})
    for k in COLOR_KEYS:
        t[k] = tuple(int(v) for v in t[k])
    t["bulbs"] = [tuple(int(v) for v in c) for c in t["bulbs"]]
    t["fireworks"] = [[tuple(int(v) for v in c) for c in pal] for pal in t["fireworks"]]
    t["shadow"] = dd.lerp_color(t["bg_top"], (0, 0, 0), 0.55)
    return t


# ---------------------------------------------------------------- options / answer

LABEL = re.compile(r"^\(?([A-Ca-c])(?:\)|[\.:\-]\s*|\s+)")


def clean_options(row):
    """Remove 'A.' / 'B)' style labels, but only when all three options carry them in order.
    (So a plain option like "are" or "an" is never clipped.)"""
    opts = [str(row[k]).strip() for k in ("option_a", "option_b", "option_c")]
    matches = [LABEL.match(o) for o in opts]
    if all(m and m.group(1).upper() == "ABC"[i] for i, m in enumerate(matches)):
        opts = [o[m.end():].strip() for o, m in zip(opts, matches)]
    return opts


def correct_choice(row, opts):
    raw = str(row["correct_option"]).strip()
    m = re.match(r"^\(?([A-Ca-c])\)?[\.:]?$", raw)
    if m:
        letter = m.group(1).upper()
        return letter, opts["ABC".index(letter)]
    for letter, text in zip("ABC", opts):
        if text.strip().lower() == raw.lower():
            return letter, text
    return "", raw


# ---------------------------------------------------------------- drawing helpers

def put_text(d, xy, text, font, fill, shadow=None, off=0, anchor="mm"):
    if shadow is not None:
        d.text((xy[0] + off, xy[1] + off), text, font=font, fill=shadow, anchor=anchor)
    d.text(xy, text, font=font, fill=fill, anchor=anchor)


def draw_rich(d, line, x0, cy, font, font_mark, size, mode, T):
    """mode 'hl': marked words sit on a golden box. mode 'ul': marked words are golden and underlined."""
    if mode == "hl":
        i = 0
        while i < len(line):
            if line[i]["mark"]:
                j = i
                while j + 1 < len(line) and line[j + 1]["mark"]:
                    j += 1
                pad = font.getlength(" ") * 0.45
                xa = x0 + line[i]["x"] - pad
                xb = x0 + line[j]["x"] + line[j]["w"] + pad
                d.rounded_rectangle((xa, cy - size * 0.58, xb, cy + size * 0.58), radius=size * 0.2, fill=T["accent"])
                i = j + 1
            else:
                i += 1
    for word in line:
        f = font_mark if word["mark"] else font
        color = T["text"]
        if word["mark"]:
            color = T["ink"] if mode == "hl" else T["accent"]
        d.text((x0 + word["x"], cy), word["t"], font=f, fill=color, anchor="lm")
        if mode == "ul" and word["mark"]:
            th = max(3, int(size * 0.13))
            y = cy + size * 0.42
            d.rectangle((x0 + word["x"], y, x0 + word["x"] + word["w"], y + th), fill=T["accent"])


def build_why_card(T, label, explanation, example, max_h):
    inner_w = P(312 - 6 - 40)
    words = eg.parse_marks(explanation)
    ex_words = eg.parse_marks(example) if example else []
    for size in range(27, 17, -1):
        font = eg.get_font("fredoka", 600, P(size))
        lines = eg.wrap_words(words, font, font, inner_w)
        ex_size = round(size * 22 / 27)
        ex_font = eg.get_font("fredoka", 500, P(ex_size))
        ex_bold = eg.get_font("fredoka", 700, P(ex_size))
        ex_lines = eg.wrap_words(ex_words, ex_font, ex_bold, inner_w) if ex_words else []
        line_h, ex_line_h = P(size * 1.25), P(ex_size * 1.35)
        height = P(25) + P(22) + P(14) + len(lines) * line_h + P(27)
        if ex_lines:
            height += P(14) + len(ex_lines) * ex_line_h
        if height <= max_h:
            break
    card = eg.rounded_sprite(P(312), height, P(22), T["card_fill"], T["card_outline"], P(3))
    d = ImageDraw.Draw(card)
    label_font = eg.get_font("poppins", 800, P(15))
    x = P(23)
    for ch in label:
        d.text((x, P(25) + P(11)), ch, font=label_font, fill=T["accent"], anchor="lm")
        x += label_font.getlength(ch) + 0.14 * P(15)
    y = P(25) + P(22) + P(14)
    for i, line in enumerate(lines):
        draw_rich(d, line, P(23), y + (i + 0.5) * line_h, font, font, P(size), "hl", T)
    y += len(lines) * line_h
    if ex_lines:
        y += P(14)
        for i, line in enumerate(ex_lines):
            draw_rich(d, line, P(23), y + (i + 0.5) * ex_line_h, ex_font, ex_bold, P(ex_size), "ul", T)
    return card


def follow_block(T, title, origin, delay):
    """FOLLOW US text + the animated social icons (or simple badges when there is no icon file)."""
    cfg = eg.CONFIG.get("branding", {})
    card_w, card_h = P(312), P(96)
    sprite = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(sprite)
    title = str(title).upper()
    font = eg.fit_font("poppins", 700, P(19), title, P(200))
    put_text(d, (card_w / 2, P(18)), title, font, T["text"], T["shadow"], P(0.8))

    path = eg.find_branding_asset("social", cfg.get("social_path") or "")
    if path:
        size = cfg.get("social_size", [220, 62])
        animation = eg.get_brand_animation(path, P(size[0]), P(size[1]), 1.0)
        if animation is not None:
            cx = origin[0] + card_w / 2
            cy = origin[1] + P(34) + P(size[1]) / 2
            icons = eg.AnimatedSprite(animation, cx, cy, delay=delay + 0.15,
                                      loop_start=float(cfg.get("social_loop_start", 1.3)),
                                      mode=str(cfg.get("social_loop_mode", "pingpong")))
            return sprite, icons

    social = cfg.get("social", {"instagram": "IG", "youtube": "YT", "facebook": "f"})
    labels = [social.get("instagram", "IG"), social.get("youtube", "YT"), social.get("facebook", "f")]
    badge, gap = P(38), P(12)
    x = (card_w - (3 * badge + 2 * gap)) / 2
    for label in labels:
        b = Image.new("RGBA", (badge, badge), (0, 0, 0, 0))
        bd = ImageDraw.Draw(b)
        bd.rounded_rectangle((0, 0, badge - 1, badge - 1), radius=P(10), fill=T["accent"], outline=T["card_outline"],
                             width=max(2, P(2)))
        bd.text((badge / 2, badge / 2 + P(1)), label, font=eg.get_font("poppins", 800, P(15)), fill=T["ink"], anchor="mm")
        sprite.paste(b, (int(x), P(48) - badge // 2 + P(8)), b)
        x += badge + gap
    return sprite, None


# ---------------------------------------------------------------- animation pieces

def ease_out_back(p):
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2


class Dyn:
    """Anything drawn by a function fn(frame, seconds_since_delay)."""

    def __init__(self, fn, delay=0.0, until=None):
        self.fn, self.delay, self.until = fn, delay, until

    def draw(self, frame, t):
        if t < self.delay or (self.until is not None and t >= self.until):
            return
        self.fn(frame, t - self.delay)


def countdown(T, cx, cy, start, digits):
    """Dark circle, golden ring that drains each second, digit that pops."""
    size, ss = P(64), 3

    def fn(frame, lt):
        i = int(lt)
        if i >= len(digits):
            return
        frac = lt - i
        n = size * ss
        tile = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        d = ImageDraw.Draw(tile)
        ring = int(n * 0.07)
        d.ellipse((0, 0, n - 1, n - 1), fill=T["card_fill"], outline=dd.lerp_color(T["card_fill"], T["accent"], 0.3), width=ring)
        box = (ring * 0.9, ring * 0.9, n - 1 - ring * 0.9, n - 1 - ring * 0.9)
        d.arc(box, -90, -90 + 360 * (1 - frac), fill=T["accent"], width=ring)
        pop = min(1.0, frac / 0.22)
        font = eg.get_font("poppins", 800, int(P(32) * ss * (0.75 + 0.25 * ease_out_back(pop))))
        d.text((n / 2, n / 2 + ss), str(digits[i]), font=font, fill=T["accent"], anchor="mm")
        tile = tile.resize((size, size), Image.LANCZOS)
        eg.paste_sprite(frame, tile, cx - size / 2, cy - size / 2)

    return Dyn(fn, delay=start, until=start + len(digits))


class LayeredScene:
    """bg  ->  decorations  ->  text  ->  cards and other front layers."""

    def __init__(self, bg, behind, text, front, duration):
        self.bg, self.behind, self.front, self.duration = bg, behind, front, duration
        box = text.getchannel("A").getbbox()
        self.box = box
        self.text = text.crop(box) if box else None

    def render(self, t):
        frame = self.bg.copy()
        for layer in self.behind:
            layer.draw(frame, t)
        if self.text is not None:
            frame.paste(self.text, (self.box[0], self.box[1]), self.text)
        for layer in self.front:
            layer.draw(frame, t)
        return frame


def asset_layers(scene_name, q_len):
    """Your own GIF / WebP / PNG decorations from config.json -> diwali -> decor -> assets."""
    behind, front = [], []
    for a in conf()["decor"].get("assets", []):
        if not a.get("enabled", True):
            continue
        which = a.get("scene", "both")
        if which not in ("both", scene_name):
            continue
        path = str(a.get("path", ""))
        full = path if os.path.isabs(path) else os.path.abspath(os.path.join(PROJECT_ROOT, path))
        if not os.path.exists(full):
            eg.note_once(f"Note: decoration {path} was not found - skipped.")
            continue
        w, h = a.get("size", [60, 60])
        animation = eg.get_brand_animation(full, P(w), P(h), float(a.get("opacity", 1.0)))
        if animation is None:
            continue
        sw, sh = animation.frames[0].size
        if a.get("center"):
            cx, cy = P(a["center"][0]), P(a["center"][1])
        else:
            cx, cy = eg.brand_center(a.get("corner", "top-left"), sw, sh)
        offset = q_len if (scene_name == "answer" and a.get("continue", True)) else 0.0
        layer = eg.AnimatedSprite(animation, cx, cy, delay=float(a.get("delay", 0.0)), offset=offset,
                                  loop_start=float(a.get("loop_start", 0.0)), mode=str(a.get("loop_mode", "loop")))
        (behind if a.get("behind", False) else front).append(layer)
    return behind, front


# ---------------------------------------------------------------- scenes

def build_question_scene(row, pack):
    T, decor, c = pack["theme"], pack["decor"], conf()
    W = eg.W
    text = Image.new("RGBA", (eg.W, eg.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(text)

    title = c["title"]
    logo = eg.build_logo_layer(0.0)
    max_title_w = P(300)
    if logo is not None:                       # keep the title clear of a logo in the top corner
        lw, lh = logo.animation.frames[0].size
        if logo.cy + lh / 2 > P(50) and logo.cy - lh / 2 < P(84):
            half = (logo.cx - lw / 2 - W / 2 - P(8)) if logo.cx >= W / 2 else (W / 2 - (logo.cx + lw / 2) - P(8))
            max_title_w = max(P(120), min(max_title_w, 2 * half))
    size = 28
    while size > 14:
        font = eg.get_font("bebas", 400, P(size))
        spacing = 0.16 * P(size)
        if sum(font.getlength(ch) for ch in title) + spacing * (len(title) - 1) <= max_title_w:
            break
        size -= 1
    eg.spaced_text(d, title, W / 2 + P(0.8), P(67) + P(0.8), font, spacing, T["shadow"])
    eg.spaced_text(d, title, W / 2, P(67), font, spacing, T["accent"])

    inst_font = eg.fit_font("bebas", 400, P(26), c["instruction"], P(300))
    pill_w, pill_h = inst_font.getlength(c["instruction"]) + P(28), P(32)
    px, py = W / 2 - pill_w / 2, P(95)
    d.rounded_rectangle((px, py, px + pill_w, py + pill_h), radius=P(12), fill=T["accent"],
                        outline=T["card_outline"], width=max(2, P(2)))
    d.text((W / 2, py + pill_h / 2), c["instruction"], font=inst_font, fill=T["ink"], anchor="mm")

    max_w = P(320)
    for size in range(40, 27, -2):
        font = eg.get_font("fredoka", 700, P(size))
        lines = eg.wrap_plain(row["question"], font, max_w)
        if len(lines) <= 3:
            break
    line_h = P(size * 1.15)
    for i, line in enumerate(lines):
        put_text(d, (W / 2, P(140) + (i + 0.5) * line_h), line, font, T["text"], T["shadow"], P(1.0))

    front = []
    opts = clean_options(row)
    for i, (letter, word) in enumerate(zip("ABC", opts)):
        card_w, card_h = P(312), P(62)
        card = eg.rounded_sprite(card_w, card_h, P(16), T["card_fill"], T["card_outline"], P(3))
        cd = ImageDraw.Draw(card)
        cd.text((P(21), card_h / 2), letter, font=eg.get_font("fredoka", 700, P(26)), fill=T["accent"], anchor="lm")
        for size in range(28, 15, -1):
            wf = eg.get_font("fredoka", 600, P(size))
            if wf.getlength(word) <= P(234):
                break
        cd.text((P(57), card_h / 2), word, font=wf, fill=T["text"], anchor="lm")
        front.append(eg.Anim(card, P(24), P(290) + i * P(76), delay=0.2 + 0.3 * i))

    front.append(countdown(T, W / 2, P(546), c["countdown_start"], eg.CONFIG["countdown"]["digits"]))
    if logo:
        front.append(logo)
    behind, over = decor.layers("question", 0.0)
    ab, af = asset_layers("question", c["durations"][0])
    return LayeredScene(pack["base"], behind + ab, text, front + af + over, c["durations"][0])


def build_answer_scene(row, pack):
    T, decor, c = pack["theme"], pack["decor"], conf()
    W, q_len = eg.W, c["durations"][0]
    text = Image.new("RGBA", (eg.W, eg.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(text)
    label_font = eg.get_font("bebas", 400, P(28))
    put_text(d, (W / 2, P(87)), c["answer_label"], label_font, T["accent"], T["shadow"], P(0.8))

    front = []
    logo = eg.build_logo_layer(q_len)
    if logo:
        front.append(logo)

    opts = clean_options(row)
    letter, answer = correct_choice(row, opts)
    card_w, card_h = P(312), P(72)
    card = eg.rounded_sprite(card_w, card_h, P(18), T["correct"], T["card_outline"], P(3))
    cd = ImageDraw.Draw(card)
    start_x = P(20)
    if letter:
        cd.text((P(20), card_h / 2), letter, font=eg.get_font("fredoka", 700, P(28)), fill=T["correct_text"], anchor="lm")
        start_x = P(56)
    for size in range(38, 19, -1):
        font = eg.get_font("fredoka", 700, P(size))
        if font.getlength(answer) <= P(312 - 56 - 20 - 34 - 12):
            break
    cd.text((start_x, card_h / 2), answer, font=font, fill=T["correct_text"], anchor="lm")
    front.append(eg.Anim(card, P(24), P(120), delay=0.1))

    why = build_why_card(T, c["why_label"], row["explanation"], row.get("example", ""), P(246))
    front.append(eg.Anim(why, P(24), P(224), delay=0.6))

    follow_y = 478
    follow, icons = follow_block(T, c["follow_title"], (P(24), P(follow_y)), 1.2)
    front.append(eg.Anim(follow, P(24), P(follow_y), delay=1.2))
    if icons is not None:
        front.append(icons)

    behind, over = decor.layers("answer", q_len)
    ab, af = asset_layers("answer", q_len)
    return LayeredScene(pack["base"], behind + ab, text, front + af + over, c["durations"][1])


def build_scenes(row, pack):
    c = conf()
    TIMELINE["durations"] = list(c["durations"])
    bursts = []
    for scene, offset in (("question", 0.0), ("answer", c["durations"][0])):
        for b in pack["decor"].bursts(scene):
            bursts.append((offset + b[0], b[3] / eg.P(1)))
    TIMELINE["bursts"] = sorted(bursts)
    return [build_question_scene(row, pack), build_answer_scene(row, pack)]


# ---------------------------------------------------------------- audio

def add_boom(buf, start, volume):
    n = int(0.45 * eg.SAMPLE_RATE)
    t = np.arange(n) / eg.SAMPLE_RATE
    freq = 45 + 90 * np.exp(-9 * t)
    phase = 2 * math.pi * np.cumsum(freq) / eg.SAMPLE_RATE
    wave_data = np.sin(phase) * np.exp(-7 * t) * np.minimum(1.0, t / 0.004) * volume
    i = int(start * eg.SAMPLE_RATE)
    if i >= len(buf):
        return
    end = min(len(buf), i + n)
    buf[i:end] += wave_data[: end - i]


def add_crackle(buf, start, volume, seed, length=0.9):
    sr = eg.SAMPLE_RATE
    rng = np.random.default_rng(seed)
    n = int(length * sr)
    t = np.arange(n) / sr
    pulses = (rng.random(n) < 0.004 * np.exp(-2.5 * t) * 4).astype(np.float64) * rng.uniform(0.3, 1.0, n)
    kernel = np.exp(-np.arange(160) / 22.0)
    snaps = np.convolve(pulses, kernel)[:n]
    snaps = np.diff(snaps * rng.standard_normal(n), prepend=0.0)
    data = snaps * volume * 1.6
    i = int(start * sr)
    if i >= len(buf):
        return
    end = min(len(buf), i + n)
    buf[i:end] += data[: end - i]


AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")


def list_music(folder, exts):
    if not folder:
        return []
    full = folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))
    if not os.path.isdir(full):
        print(f"Note: music folder not found: {full} - continuing without background music.")
        return []
    exts = tuple(e.lower() if e.startswith(".") else "." + e.lower() for e in exts)
    return sorted(os.path.join(full, f) for f in os.listdir(full) if f.lower().endswith(exts))


def decode_audio(path):
    """Decode any audio file to a mono float array at the engine sample rate (via ffmpeg)."""
    ffmpeg = eg.find_ffmpeg_executable()
    if not ffmpeg:
        return None
    cmd = [ffmpeg, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(eg.SAMPLE_RATE), "-f", "f32le", "-"]
    try:
        out = subprocess.run(cmd, capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"Note: could not read music file {os.path.basename(path)}: {exc}")
        return None
    data = np.frombuffer(out, dtype="<f4").astype(np.float64)
    return data if len(data) > eg.SAMPLE_RATE // 2 else None


def add_music(buf, music):
    """Mix `count` randomly picked tracks from the music folder across the video, crossfading."""
    files = list_music(music.get("folder", "Audio/Diwali"), music.get("extensions", AUDIO_EXTS))
    if not files:
        return []
    count = max(1, int(music.get("count", 1) or 1))
    picks = random.sample(files, min(count, len(files)))
    if music.get("shuffle", True) is False:
        picks.sort()
    sr = eg.SAMPLE_RATE
    total = len(buf)
    xf = int(max(0.0, float(music.get("crossfade", 1.2))) * sr)
    fade_in = int(float(music.get("fade_in", 0.4)) * sr)
    fade_out = int(float(music.get("fade_out", 1.2)) * sr)
    gain = float(music.get("volume", 0.35))
    clips = []
    for p in picks:
        data = decode_audio(p)
        if data is not None:
            peak = float(np.max(np.abs(data))) or 1.0
            clips.append((p, data / peak))
    if not clips:
        return []
    n = len(clips)
    seg = total / n
    for k, (p, data) in enumerate(clips):
        a = max(0, int(k * seg - xf / 2))
        b = min(total, int((k + 1) * seg + xf / 2))
        length = b - a
        if length <= 0:
            continue
        offset = 0
        if music.get("random_start", False) and len(data) > length + sr:
            offset = random.randint(0, len(data) - length)
        piece = data[offset:offset + length]
        if len(piece) < length:                      # short track: loop it
            piece = np.resize(piece, length)
        piece = piece.copy()
        ramp_in = fade_in if k == 0 else xf
        ramp_out = fade_out if k == n - 1 else xf
        if ramp_in > 0:
            m = min(ramp_in, length)
            piece[:m] *= np.linspace(0, 1, m)
        if ramp_out > 0:
            m = min(ramp_out, length)
            piece[-m:] *= np.linspace(1, 0, m)
        buf[a:b] += piece * gain
    return [os.path.basename(p) for p, _ in clips]


def build_audio(path):
    c, audio = conf(), eg.CONFIG["audio"]
    snd = c["sounds"]
    q_len, a_len = c["durations"]
    sr = eg.SAMPLE_RATE
    buf = np.zeros(int((q_len + a_len + 0.5) * sr))
    vol = audio["volume"]

    music = snd.get("music") or {}
    if music.get("enabled", False):
        music = dict(music)
        music["count"] = max(1, int(music.get("count", 1) or 1))
        used = add_music(buf, music)
        if used:
            print("   music: " + ", ".join(used))

    vol = vol * float(snd.get("effects_volume", 0.3))      # master level for every beep/ding/tick (music is separate)

    if snd.get("option_blips", False):
        for i in range(3):
            eg.add_tone(buf, 0.2 + 0.3 * i, 520, 0.08, vol * 0.25, decay=40)
    start = c["countdown_start"]
    digits = len(eg.CONFIG["countdown"]["digits"])
    if snd.get("riser", False):
        eg.add_riser(buf, start, digits, 220, 880, vol * 0.18)
    if snd.get("clock_ticks", audio.get("clock_ticks", False)):
        tick_vol = float(snd.get("clock_tick_volume", 0.3))      # 0.3 = original loudness
        for k in range(digits * 2):
            eg.add_tone(buf, start + 0.5 * k + 0.25, 1900 if k % 2 == 0 else 1500, 0.05, vol * tick_vol, decay=120)
    for i, hz in enumerate(audio["tick_hz"][:digits]):
        eg.add_tone(buf, start + i, hz, 0.18, vol * 0.7 * float(snd.get("digit_tone_volume", 1.0)), decay=14)
    if snd.get("transition_voice", False):
        eg.add_transition_voice(buf, max(start + digits, q_len - 0.5), vol * 0.5)

    if snd.get("fireworks", False):
        for k, (t, radius) in enumerate(TIMELINE["bursts"]):
            big = min(1.0, radius / 90)
            add_boom(buf, t, vol * (0.35 + 0.25 * big))
            add_crackle(buf, t + 0.05, vol * 0.22, seed=100 + k)

    if snd.get("answer_ding", False):
        eg.add_tone(buf, q_len + 0.1, 1046.5, 0.5, vol * 0.6, decay=6)
        eg.add_tone(buf, q_len + 0.2, 1568.0, 0.6, vol * 0.5, decay=6)
    if c["sounds"].get("chime", False):
        for k, hz in enumerate((1318.5, 1568.0, 2093.0, 2637.0)):
            eg.add_tone(buf, q_len + 1.2 + 0.1 * k, hz, 0.9, vol * 0.3, decay=3.5)
    if snd.get("option_blips", False):
        eg.add_tone(buf, q_len + 0.6, 520, 0.08, vol * 0.25, decay=40)

    peak = float(np.max(np.abs(buf)))
    if peak > 0.95:
        buf = buf * (0.95 / peak)
    pcm = (np.clip(buf, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes(pcm.tobytes())


# ---------------------------------------------------------------- data + main

def load_rows(args, c):
    def absolute(p):
        return p if os.path.isabs(p) else os.path.abspath(os.path.join(PROJECT_ROOT, p))

    cache, local = absolute(c["cache_file"]), absolute(c["csv_fallback"])
    if args.input:
        if not args.input.lower().startswith(("http://", "https://")) and not os.path.exists(absolute(args.input)):
            raise SystemExit(f"Input file not found: {args.input}")
        return eg.read_csv_rows(args.input, fallback_path=cache), args.input
    url = str(c.get("sheet_url", "")).strip()
    if url.lower().startswith("http"):
        try:
            return eg.read_csv_rows(url, fallback_path=cache), "your Google Sheet"
        except SystemExit as err:
            print(f"Could not use the sheet: {err}")
            if not os.path.exists(local):
                raise
            print("Using the local CSV instead.")
    if not os.path.exists(local):
        raise SystemExit(f"No data found. Put your questions in {os.path.relpath(local, PROJECT_ROOT)}, "
                         "or set diwali.sheet_url in config.json, or use --input file.csv")
    return eg.read_csv_rows(local), os.path.relpath(local, PROJECT_ROOT)


def make_pack(theme_raw, decor_cfg):
    T = resolve_theme(theme_raw)
    decor = dd.DiwaliDecor(eg.W, eg.H, eg.P, T, decor_cfg)
    base = decor.paint_background()
    return {"theme": T, "decor": decor, "base": base}


def main():
    default_output = os.path.join(PROJECT_ROOT, "Output", "Diwali")
    parser = argparse.ArgumentParser(description="Generate Diwali-themed English quiz videos.")
    parser.add_argument("--input", default=None, help="CSV file or Google Sheet CSV link (overrides config).")
    parser.add_argument("--output", default=default_output, help="Folder for generated MP4 files.")
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"), help="JSON file with your settings.")
    parser.add_argument("--fonts", default=None, help="Folder with the .ttf files (default: project fonts folder).")
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
    parser.add_argument("--limit", type=int, default=None, help="Only the first N rows.")
    parser.add_argument("--theme", default=None, help="Use only this theme name for every video.")
    parser.add_argument("--theme-start", type=int, default=0, help="Which theme the cycle starts on (0 = first).")
    args = parser.parse_args()

    if not os.path.isabs(args.output):
        args.output = os.path.abspath(os.path.join(PROJECT_ROOT, args.output))
    if not os.path.isabs(args.config):
        args.config = os.path.abspath(os.path.join(PROJECT_ROOT, args.config))

    config = eg.load_config(args.config)
    c = eg.deep_merge(copy.deepcopy(DIWALI_DEFAULTS), config.get("diwali", {}))
    config["diwali"] = c
    durations = c["durations"]
    if not (isinstance(durations, list) and len(durations) == 2 and all(x > 0 for x in durations)):
        print("Note: diwali.durations must be two numbers. Using defaults.")
        c["durations"] = list(DIWALI_DEFAULTS["durations"])
    config["video"]["durations"] = c["durations"]
    config["countdown"]["start_at"] = c["countdown_start"]
    eg.configure(config)
    eg.FONT_DIRS.insert(0, args.fonts or os.path.join(PROJECT_ROOT, config["fonts_dir"]))

    rows, source = load_rows(args, c)
    if not rows:
        raise SystemExit("The data has no question rows.")
    if args.limit:
        rows = rows[: args.limit]
    print(f"Read {len(rows)} question(s) from {source}.")

    themes = c["themes"] or [DEFAULT_THEME]
    if args.theme:
        themes = [t for t in themes if t.get("name") == args.theme]
        if not themes:
            raise SystemExit(f"No theme named '{args.theme}'. Names: " + ", ".join(t.get("name", "?") for t in c["themes"]))
    mode = c.get("theme_mode", "cycle")
    print(f"Themes: {[t.get('name') for t in themes]} (mode: {mode})")

    packs, last = {}, None
    os.makedirs(args.output, exist_ok=True)
    for i, row in enumerate(rows, 1):
        eg.check_row(row, i)
        idx = eg.pick_style_index(len(themes), i - 1 + args.theme_start, mode, last)
        last = idx
        if idx not in packs:
            packs[idx] = make_pack(themes[idx], c["decor"])
        pack = packs[idx]
        print(f"Row {i}: theme '{themes[idx].get('name', idx)}'")

        if args.preview:
            scenes = build_scenes(row, pack)
            q = os.path.join(args.output, f"preview_{i:03d}_question.png")
            a = os.path.join(args.output, f"preview_{i:03d}_answer.png")
            scenes[0].render(c["countdown_start"] + 1.8).save(q)
            scenes[1].render(1.1).save(a)
            print(f"Created: {q}\nCreated: {a}")
        else:
            path = os.path.join(args.output, f"diwali_quiz_{i:03d}.mp4")
            eg.make_video(row, path, pack, scenes_fn=build_scenes, audio_fn=build_audio)
            print(f"Created: {path}")

    if eg.MISSING_FONTS:
        print("\nNote: font files not found for: " + ", ".join(sorted(eg.MISSING_FONTS)) +
              ". A plain system font was used. See english_short_generator.py for the .ttf names.")


if __name__ == "__main__":
    main()