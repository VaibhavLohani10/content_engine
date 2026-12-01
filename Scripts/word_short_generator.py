"""
Word Shorts Generator  -  English word + meaning + example, in English and/or Hindi
Reads your Google Sheet (or a local CSV) and makes one 9:16 (1080x1920) video per word.
Same look, fonts and sound engine as english_short_generator.py, so keep both files in one folder.

Each video has three scenes (the length of scenes 2 and 3 adapts to how much text there is):
  1. WORD     - "WORD OF THE DAY", the word on a big card, part of speech, pronunciation, 3-2-1 countdown
  2. MEANING  - green card (English meaning) and navy card (Hindi meaning)
  3. EXAMPLE  - cream card (English example) and yellow card (Hindi example), then a follow button

------------------------------------------------------------------------------------------------
GOOGLE SHEET
------------------------------------------------------------------------------------------------
Row 1 must be these headers (any capitals; only "word" and one meaning are required):

    word | meaning | meaning_hi | example | example_hi | pos | pronunciation

    word          Resilient
    meaning       Able to recover quickly after difficulties          (English)
    meaning_hi    मुश्किलों के बाद जल्दी संभल जाने वाला                    (Hindi)
    example       She stayed resilient after losing her job.
    example_hi    नौकरी जाने के बाद भी उसने खुद को *जल्दी संभाल लिया*।
    pos           adjective            (optional, shown as a small label on the word card)
    pronunciation रिज़िल्यंट             (optional, write it in Hindi or simple English letters)

  * Leave any column blank and that card is simply skipped. The meaning columns are not strict:
    text with Hindi letters always gets the navy "Hindi" card, anything else the green one.
    The same goes for example and example_hi.
  * Put *stars* around the part you want highlighted. In the English example the word itself is
    highlighted automatically (also forms like "procrastinating" for "procrastinate").

Link the sheet in config.json:

    {
      "word": {
        "sheet_url": "https://docs.google.com/spreadsheets/d/XXXXXXXXXXXX/edit?gid=0#gid=0"
      }
    }

  In Google Sheets click Share -> General access -> "Anyone with the link" -> Viewer.
  (File -> Share -> Publish to web also works; paste that link instead.)
  Copy the browser address of the tab you want. The gid=... part picks the tab.
  Without internet the last downloaded copy (sheet_cache.csv) is used.

------------------------------------------------------------------------------------------------
INSTALL AND RUN
------------------------------------------------------------------------------------------------
    python -m pip install --upgrade pillow numpy
    ffmpeg must be on your PATH (winget install ffmpeg  /  brew install ffmpeg)
    For Hindi, check that Pillow has RAQM support:
      python -c "from PIL import features; print(features.check('raqm'))"
    It must print True; if not, install a Pillow build that includes libraqm/HarfBuzz.

    Fonts: put these in a "fonts" folder next to the scripts (all free from fonts.google.com):
      Baloo2[wght].ttf        <- needed for Hindi text
      Fredoka[wdth,wght].ttf  BebasNeue-Regular.ttf  Poppins-Bold.ttf  Poppins-ExtraBold.ttf
    Hindi also requires a Pillow build with RAQM support for correct Devanagari shaping.

    python word_short_generator.py                 makes videos for new rows only
    python word_short_generator.py --force         remakes every row
    python word_short_generator.py --only resilient   remakes one word
    python word_short_generator.py --preview       PNG stills only (fast, to check the layout)
    python word_short_generator.py --input words.csv   use a local CSV instead of the sheet
    python word_short_generator.py --limit 3       only the first 3 rows
    python word_short_generator.py --style-start 2   cycle begins at the 3rd style
    python word_short_generator.py --no-tts         skip generated speech

Optional speech uses edge-tts (`python -m pip install edge-tts`); the first run needs internet.
Generated clips are cached in Audio/TTS. Hindi text is spoken with the configured Hindi voice.

Videos are saved as videos_words/word_<word>.mp4. A video that already exists is skipped,
so you can keep adding rows to the sheet and run the script again.

STYLES: the same style list as the other generators is used (config.json -> "styles", shared at the
top level, or "word" -> "styles" for word-only looks). Every video gets one style:
    "style_mode": "cycle"   by the row's place in the sheet, so a word keeps its style on later runs
    "style_mode": "random"  a random style per video (never the same one twice in a row)
"""
import argparse
import copy
import csv
import io
import math
import os
import re
import sys
import urllib.error
import urllib.request
import wave
from functools import lru_cache

import numpy as np
from PIL import features

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
try:
    import english_short_generator as eg
except ImportError:
    raise SystemExit("english_short_generator.py must be in the same folder as this script.")
try:
    import tts_helper
except ImportError:
    tts_helper = None

NO_TTS = False

Image, ImageDraw = eg.Image, eg.ImageDraw

WORD_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": os.path.join(PROJECT_ROOT, "Input", "WordMeaning", "word_meaning.csv"),
    "cache_file": os.path.join(PROJECT_ROOT, "Testing", "word_sheet_cache.csv"),
    "title": "WORD OF THE DAY",
    "hint": "Do you know the meaning?",
    "follow_text": "FOLLOW for a new word every day",
    "labels": {
        "meaning_en": "MEANING",
        "meaning_hi": "अर्थ",
        "example_en": "EXAMPLE",
        "example_hi": "उदाहरण",
    },
    "word_scene_seconds": 5.5,
    "countdown_start": 2.5,
    "reading_chars_per_second": 18,   # how fast viewers are expected to read
    "min_scene_seconds": 5.0,
    "max_scene_seconds": 13.0,
    "tail_seconds": 1.8,              # time the follow button stays after the last card
    "tts": {
        "read_word": True,
        "read_meaning": True,
        "read_example": True,
        "gap": 0.1,
        "phrases": {
            "word_of_the_day": "Word of the day!",
            "do_you_know": "Do you know the meaning?",
            "it_means": "It means...",
            "for_example": "For example...",
            "outro": "Follow for a new word every day!",
        },
    },
}

# Baloo 2 = rounded font with Hindi (Devanagari) and Latin letters; it pairs well with Fredoka.
eg.FONT_SPECS["baloo"] = {
    "static": {
        400: ["Baloo2-Regular.ttf"], 500: ["Baloo2-Medium.ttf"], 600: ["Baloo2-SemiBold.ttf"],
        700: ["Baloo2-Bold.ttf"], 800: ["Baloo2-ExtraBold.ttf"],
    },
    "variable": ["Baloo2[wght].ttf", "Baloo2-VariableFont_wght.ttf", "Baloo 2.ttf"],
}

HINDI_SYSTEM_FONTS = [
    "C:/Windows/Fonts/NirmalaB.ttf", "C:/Windows/Fonts/Nirmala.ttf", "C:/Windows/Fonts/mangalb.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
]

WORD_VOICE_DEFAULTS = {
    "enabled": True,
    "folder": "Audio/Voice/Word",
    "gain": 1.0,
    "effects_scale": 0.5,            # beeps/ticks are scaled by this while the voice is on (0 = no beeps)
    "music_duck": 0.45,              # background music drops to this level under a voice line (1 = off)
    # scene: "word" (card + countdown), "meaning", "example"
    # at = seconds after the scene starts (negative = seconds before it ends); end_at = the clip ends there
    "clips": [
        {"file": "word_of_the_day", "scene": "word", "at": 0.15},       # "Word of the day!"
        {"file": "do_you_know", "scene": "word", "at": 1.45},           # "Do you know the meaning?"
        {"file": "it_means", "scene": "meaning", "end_at": 0.3},        # "It means..." (ends as the card appears)
        {"file": "for_example", "scene": "example", "end_at": 0.3},     # "For example..." (optional)
        {"file": "outro", "scene": "example", "at": -3.0},              # "Follow for a new word every day!" (optional)
    ],
}

MUTED = (84, 94, 120)
ALIASES = {
    "word": ["word", "vocab", "vocabulary"],
    "meaning": ["meaning", "meaning_en", "english_meaning", "meaning_english", "definition"],
    "meaning_hi": ["meaning_hi", "hindi_meaning", "meaning_hindi", "hindi"],
    "example": ["example", "example_en", "english_example", "example_english", "sentence"],
    "example_hi": ["example_hi", "hindi_example", "example_hindi"],
    "pos": ["pos", "part_of_speech", "type"],
    "pron": ["pronunciation", "pron", "pronounce"],
}


def cfg():
    return eg.CONFIG["word"]


def P(value):
    return eg.P(value)


def C(name):
    return eg.COL[name]


def has_deva(text):
    return any("\u0900" <= ch <= "\u097f" for ch in text)


# ---------------------------------------------------------------- fonts


@lru_cache(maxsize=None)
def hi_font(weight, size):
    layout_engine = eg.ImageFont.Layout.RAQM
    if eg._find(eg.FONT_SPECS["baloo"]["variable"] + sum(eg.FONT_SPECS["baloo"]["static"].values(), [])):
        return eg.get_font("baloo", weight, size, layout_engine=layout_engine)
    for path in HINDI_SYSTEM_FONTS:
        if os.path.exists(path):
            eg.MISSING_FONTS.add("baloo (needed for Hindi; a system Hindi font was used)")
            return eg.ImageFont.truetype(path, size, layout_engine=layout_engine)
    return eg.get_font("baloo", weight, size, layout_engine=layout_engine)


def text_font(text, weight, size_px, latin="fredoka"):
    """Hindi text -> Baloo 2, everything else -> Fredoka (or the family you name)."""
    if has_deva(text):
        return hi_font(weight, int(round(size_px)))
    return eg.get_font(latin, weight, size_px)


def fit_text_font(text, weight, size_px, max_w, latin="fredoka", min_px=12):
    while size_px > min_px:
        font = text_font(text, weight, size_px, latin)
        if font.getlength(text) <= max_w:
            return font
        size_px -= 1
    return text_font(text, weight, min_px, latin)


# ---------------------------------------------------------------- reading the sheet


class SheetError(Exception):
    pass


def sheet_csv_url(url):
    """Turns any Google Sheets link into a direct CSV download link."""
    u = url.strip()
    gid = re.search(r"[?&#]gid=(\d+)", u)
    if "/spreadsheets/d/e/" in u:                                    # "Publish to web" link
        base = u.split("?")[0].split("#")[0]
        base = re.sub(r"/pub(html)?$", "/pub", base)
        if not base.endswith("/pub"):
            base = base.rstrip("/") + "/pub"
        query = "output=csv" + (f"&gid={gid.group(1)}&single=true" if gid else "")
        return f"{base}?{query}"
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", u)
    if m:
        return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv&gid={gid.group(1) if gid else 0}"
    return u                                                         # already a direct CSV link


def download_sheet(url, cache_path):
    csv_url = sheet_csv_url(url)
    request = urllib.request.Request(csv_url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as err:
        if err.code in (401, 403, 404):
            raise SheetError(f"Google answered {err.code}. Check the link, and that sharing is set to "
                             "'Anyone with the link: Viewer'.")
        raise SheetError(f"Google answered {err.code}.")
    except (urllib.error.URLError, OSError) as err:
        raise SheetError(f"Could not reach the sheet ({getattr(err, 'reason', err)}).")
    text = raw.decode("utf-8-sig", errors="replace")
    head = text[:600].lower()
    if "<html" in head or "<!doctype html" in head:
        raise SheetError("Google returned a web page instead of data. Set sharing to "
                         "'Anyone with the link: Viewer' (or use File -> Share -> Publish to web).")
    with open(cache_path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return text


def load_csv_text(args, conf):
    if args.input:
        source = args.input
        if source.lower().startswith(("http://", "https://")):
            cache = os.path.join(HERE, conf["cache_file"])
            try:
                return download_sheet(source, cache), "your Google Sheet"
            except SheetError as err:
                print(f"Sheet problem: {err}")
                if os.path.exists(cache):
                    print(f"Using the last downloaded copy ({conf['cache_file']}) instead.")
                    with open(cache, encoding="utf-8-sig", newline="") as handle:
                        return handle.read(), "the saved copy of your sheet"
                raise SystemExit(str(err))
        with open(source, encoding="utf-8-sig", newline="") as handle:
            return handle.read(), f"file {source}"

    fallback = conf["csv_fallback"]
    if not os.path.isabs(fallback):
        fallback = os.path.abspath(os.path.join(PROJECT_ROOT, fallback))
    if os.path.exists(fallback):
        with open(fallback, encoding="utf-8-sig", newline="") as handle:
            return handle.read(), f"file {os.path.relpath(fallback, PROJECT_ROOT)}"

    cache = os.path.join(HERE, conf["cache_file"])
    url = str(conf.get("sheet_url", "")).strip()
    problem = ""
    if url.lower().startswith("http"):
        try:
            return download_sheet(url, cache), "your Google Sheet"
        except SheetError as err:
            problem = str(err)
            print(f"Sheet problem: {problem}")
        if os.path.exists(cache):
            print(f"Using the last downloaded copy ({conf['cache_file']}) instead.")
            with open(cache, encoding="utf-8-sig", newline="") as handle:
                return handle.read(), "the saved copy of your sheet"
    raise SystemExit(problem or "No data: add \"sheet_url\" under \"word\" in config.json, or use --input words.csv")


def read_rows(text):
    rows = []
    for number, raw in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        clean = {}
        for key, value in raw.items():
            if key is None:
                continue
            name = re.sub(r"[^a-z0-9]+", "_", key.strip().lower()).strip("_")
            clean[name] = (value or "").strip()
        row = {}
        for canon, names in ALIASES.items():
            row[canon] = next((clean[n] for n in names if clean.get(n)), "")
        row["_line"] = number
        if row["word"]:
            rows.append(row)
    return rows


def check_row(row):
    if not (row["meaning"] or row["meaning_hi"]):
        raise SystemExit(f"Sheet row {row['_line']} ('{row['word']}'): add a meaning or meaning_hi.")


# ---------------------------------------------------------------- drawing pieces


def hard_shadow_card(w, h, radius, fill, outline, border, shadow, off):
    sprite = Image.new("RGBA", (w + off, h + off), (0, 0, 0, 0))
    back = eg.rounded_sprite(w, h, radius, shadow)
    sprite.paste(back, (off, off), back)
    card = eg.rounded_sprite(w, h, radius, fill, outline, border)
    sprite.paste(card, (0, 0), card)
    return sprite


def spaced_width(text, font, spacing):
    return sum(font.getlength(ch) for ch in text) + spacing * (len(text) - 1)


def pill_sprite(text, fill, color, height_units=26, hindi_size=17, latin_size=13):
    h = P(height_units)
    if has_deva(text):
        font, spacing = hi_font(700, P(hindi_size)), 0
        width = font.getlength(text)
    else:
        font = eg.get_font("poppins", 800, P(latin_size))
        spacing = 0.12 * P(latin_size)
        width = spaced_width(text, font, spacing)
    pad = P(13)
    sprite = eg.rounded_sprite(int(width + 2 * pad), h, h // 2, fill)
    d = ImageDraw.Draw(sprite)
    if spacing:
        x = pad
        for ch in text:
            d.text((x, h / 2), ch, font=font, fill=color, anchor="lm")
            x += font.getlength(ch) + spacing
    else:
        d.text((pad, h / 2 + P(1)), text, font=font, fill=color, anchor="lm")
    return sprite


def draw_rich(d, line, x0, cy, f, fb, size, color, hl):
    if hl:
        i = 0
        while i < len(line):
            if line[i]["mark"]:
                j = i
                while j + 1 < len(line) and line[j + 1]["mark"]:
                    j += 1
                pad = f.getlength(" ") * 0.5
                xa = x0 + line[i]["x"] - pad
                xb = x0 + line[j]["x"] + line[j]["w"] + pad
                d.rounded_rectangle((xa, cy - size * 0.62, xb, cy + size * 0.62), radius=size * 0.22, fill=hl)
                i = j + 1
            else:
                i += 1
    for word in line:
        d.text((x0 + word["x"], cy), word["t"], font=(fb if word["mark"] else f), fill=color, anchor="lm")


def auto_mark(example, word):
    """Wrap the word (or a form of it, like 'procrastinating') in *stars* if the writer did not."""
    if "*" in example:
        return example
    word = word.strip()
    for cut in (0, 1, 2):
        stem = word[: len(word) - cut]
        if len(stem) < 4 and cut:
            break
        m = re.search(r"\b" + re.escape(stem) + r"\w*", example, flags=re.IGNORECASE)
        if m:
            a, b = m.span()
            return example[:a] + "*" + example[a:b] + "*" + example[b:]
    return example


# Card looks: (kind, language) -> colours
def card_style(kind, hindi):
    if kind == "meaning":
        if hindi:
            return dict(fill=C("navy"), outline=None, text=C("white"), pill_fill=C("yellow"),
                        pill_text=C("navy"), shadow=C("yellow"), hl=None)
        return dict(fill=C("green"), outline=None, text=C("white"), pill_fill=C("yellow"),
                    pill_text=C("navy"), shadow=C("navy"), hl=None)
    if hindi:
        return dict(fill=C("yellow"), outline=C("navy"), text=C("navy"), pill_fill=C("navy"),
                    pill_text=C("yellow"), shadow=C("navy"), hl=C("white"))
    return dict(fill=C("cream"), outline=C("navy"), text=C("navy"), pill_fill=C("navy"),
                pill_text=C("yellow"), shadow=C("navy"), hl=C("yellow"))


def build_card(kind, text, label, max_h, start_size):
    """Returns (plain sprite, highlighted sprite or None, total height incl. shadow).
    Text shrinks until the card fits max_h."""
    hindi = has_deva(text)
    st = card_style(kind, hindi)
    w, off, radius = P(306), P(6), P(22)
    border = P(3) if st["outline"] else 0
    inner_w = P(306 - 46)
    weight = 600 if kind == "meaning" else 500
    words = eg.parse_marks(text)
    pill_h, top, gap, bottom = P(26), P(20), P(14), P(22)
    for size in range(start_size, 17, -1):
        f = text_font(text, weight, P(size))
        fb = text_font(text, 700, P(size))
        lines = eg.wrap_words(words, f, fb, inner_w)
        lh = P(size * (1.5 if hindi else 1.27))
        h = top + pill_h + gap + len(lines) * lh + bottom
        if h <= max_h:
            break
    has_marks = st["hl"] is not None and any(x["mark"] for x in words)

    def render(highlight):
        sprite = hard_shadow_card(w, h, radius, st["fill"], st["outline"], border, st["shadow"], off)
        pill = pill_sprite(label, st["pill_fill"], st["pill_text"])
        sprite.paste(pill, (P(20), top), pill)
        d = ImageDraw.Draw(sprite)
        y0 = top + pill_h + gap
        for i, line in enumerate(lines):
            draw_rich(d, line, P(23), y0 + (i + 0.5) * lh, f, fb, P(size), st["text"],
                      st["hl"] if highlight else None)
        return sprite

    return render(False), (render(True) if has_marks else None), h + off


# ---------------------------------------------------------------- animation pieces


def ease_out_back(p):
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2


class Pop:
    """Sprite that pops in with a little overshoot. pulse=True makes it breathe afterwards."""

    def __init__(self, sprite, x, y, delay=0.0, until=None, pulse=False):
        self.sprite, self.x, self.y = sprite, x, y
        self.delay, self.until, self.pulse = delay, until, pulse

    def draw(self, frame, t):
        local = t - self.delay
        if local < 0 or (self.until is not None and t >= self.until):
            return
        dur = 0.45
        p = min(1.0, local / dur)
        if p >= 1.0:
            scale = 1.0 + (0.035 * math.sin((local - dur) * 2 * math.pi / 1.1) if self.pulse else 0.0)
        else:
            scale = 0.5 + 0.5 * ease_out_back(p)
        opacity = min(1.0, p * 3)
        w, h = self.sprite.size
        if abs(scale - 1.0) < 0.004:
            eg.paste_sprite(frame, self.sprite, self.x, self.y, opacity)
            return
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        eg.paste_sprite(frame, self.sprite.resize((nw, nh), Image.BICUBIC),
                        self.x + (w - nw) / 2, self.y + (h - nh) / 2, opacity)


class Dyn:
    """Anything drawn by a function fn(frame, seconds_since_delay)."""

    def __init__(self, fn, delay=0.0, until=None):
        self.fn, self.delay, self.until = fn, delay, until

    def draw(self, frame, t):
        if t < self.delay or (self.until is not None and t >= self.until):
            return
        self.fn(frame, t - self.delay)


def wipe_overlay(sprite, x, y, start, duration=0.7):
    """Reveals the highlighted version of a card from left to right (the marker-pen effect)."""
    w, h = sprite.size

    def fn(frame, lt):
        frac = min(1.0, lt / duration)
        frac = 1 - (1 - frac) ** 2
        cut = max(1, int(w * frac))
        piece = sprite.crop((0, 0, cut, h))
        frame.paste(piece, (int(x), int(y)), piece)

    return Dyn(fn, delay=start)


def sparkle_sprite(size_px, ss=4):
    n = size_px * ss
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c, big, small = n / 2, n * 0.46, n * 0.13
    pts = []
    for k in range(8):
        r = big if k % 2 == 0 else small
        ang = math.pi / 4 * k - math.pi / 2
        pts.append((c + r * math.cos(ang), c + r * math.sin(ang)))
    d.polygon(pts, fill=C("yellow"))
    d.line(pts + [pts[0]], fill=C("navy"), width=max(2, int(n * 0.045)), joint="curve")
    return img.resize((size_px, size_px), Image.LANCZOS)


def sparkle(cx, cy, size_units, delay, phase=0.0):
    sprite = sparkle_sprite(P(size_units))
    n = sprite.size[0]

    def fn(frame, lt):
        pop = min(1.0, lt / 0.5)
        s = (0.2 + 0.8 * ease_out_back(pop)) * (1 + 0.1 * math.sin(lt * 4.5 + phase))
        angle = 10 * math.sin(lt * 2.2 + phase)
        piece = sprite.rotate(angle, resample=Image.BICUBIC)
        side = max(1, int(n * s))
        piece = piece.resize((side, side), Image.BICUBIC)
        eg.paste_sprite(frame, piece, cx - side / 2, cy - side / 2, min(1.0, pop * 3))

    return Dyn(fn, delay=delay)


def bar_limits():
    """Left and right end of the progress bar (pixels).

    The bar runs along the top of the video. If the animated logo sits in that same strip
    (for example logo_corner "top-right"), the bar stops a little short of it instead of running under it.
    """
    x0, x1 = P(34), P(326)
    logo = eg.build_logo_layer(0.0)
    if logo is not None:
        w, h = logo.animation.frames[0].size
        left, right = logo.cx - w / 2, logo.cx + w / 2
        top, bottom = logo.cy - h / 2, logo.cy + h / 2
        if top < P(26) + P(5) and bottom > P(26):               # same height as the bar
            if logo.cx >= eg.W / 2:
                x1 = min(x1, left - P(10))
            else:
                x0 = max(x0, right + P(10))
    return x0, x1


def progress_bar(offset, starts, durations):
    (x0, x1), gap = bar_limits(), P(6)
    seg = (x1 - x0 - 2 * gap) / 3
    y, h = P(26), P(5)

    def fn(frame, lt):
        tg = offset + lt
        d = ImageDraw.Draw(frame)
        for k in range(3):
            xa = x0 + k * (seg + gap)
            d.rounded_rectangle((xa, y, xa + seg, y + h), radius=h / 2, fill=(222, 224, 232))
            frac = min(1.0, max(0.0, (tg - starts[k]) / durations[k]))
            if frac > 0:
                d.rounded_rectangle((xa, y, xa + max(h, seg * frac), y + h), radius=h / 2, fill=C("navy"))

    return Dyn(fn)


def countdown(cx, cy, start, digits):
    """Navy circle, yellow ring that drains each second, digit that pops."""
    size = P(68)
    ss = 3

    def fn(frame, lt):
        i = int(lt)
        if i >= len(digits):
            return
        frac = lt - i
        n = size * ss
        tile = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        d = ImageDraw.Draw(tile)
        d.ellipse((0, 0, n - 1, n - 1), fill=C("navy"))
        ring = n * 0.07
        box = (ring * 0.9, ring * 0.9, n - 1 - ring * 0.9, n - 1 - ring * 0.9)
        d.arc(box, -90, -90 + 360 * (1 - frac), fill=C("yellow"), width=int(ring))
        pop = min(1.0, frac / 0.22)
        font = eg.get_font("poppins", 800, int(P(34) * ss * (0.75 + 0.25 * ease_out_back(pop))))
        d.text((n / 2, n / 2 + ss), str(digits[i]), font=font, fill=C("yellow"), anchor="mm")
        tile = tile.resize((size, size), Image.LANCZOS)
        eg.paste_sprite(frame, tile, cx - size / 2, cy - size / 2)

    return Dyn(fn, delay=start, until=start + len(digits))


# ---------------------------------------------------------------- scenes


def draw_title(d, text):
    size = 28
    while size > 14:
        font = eg.get_font("bebas", 400, P(size))
        spacing = 0.16 * P(size)
        if spaced_width(text, font, spacing) <= P(300):
            break
        size -= 1
    eg.spaced_text(d, text, eg.W / 2, P(70), font, spacing, C("navy"))


def marker_text(d, text, cx, cy, font):
    """Text with a yellow highlighter swipe across its lower half."""
    l, t, r, b = d.textbbox((cx, cy), text, font=font, anchor="mm")
    pad = P(7)
    d.rounded_rectangle((l - pad, t + (b - t) * 0.5, r + pad, b - (b - t) * 0.04),
                        radius=P(7), fill=C("yellow"))
    d.text((cx, cy), text, font=font, fill=C("navy"), anchor="mm")


def reading_time(texts):
    conf = cfg()
    chars = sum(len(t) for t in texts)
    return min(max(2.0 + chars / conf["reading_chars_per_second"], conf["min_scene_seconds"]),
               conf["max_scene_seconds"])


def build_word_scene(row, base, durations, starts, timeline):
    conf = cfg()
    static = base.copy()
    d = ImageDraw.Draw(static)
    draw_title(d, conf["title"])

    word = row["word"]
    inner_w = P(268)
    for size in range(74, 31, -2):
        font = text_font(word, 700, P(size))
        lines = eg.wrap_plain(word, font, inner_w)
        if len(lines) <= 2 and all(font.getlength(x) <= inner_w for x in lines):
            break
    lh = P(size * 1.08)
    pos = row["pos"].upper() if row["pos"] and not has_deva(row["pos"]) else row["pos"]
    pron = row["pron"]
    pron_font = fit_text_font(pron, 500, P(26), P(268)) if pron else None

    top, bottom = P(24), P(28)
    pill_block = (P(26) + P(16)) if pos else 0
    pron_block = (P(8) + P(34)) if pron else 0
    content = pill_block + len(lines) * lh + pron_block
    h = max(top + content + bottom, P(190))
    top = (h - content) // 2                      # centre the content when the card is taller than needed
    off = P(7)
    card_w = P(306)
    card = hard_shadow_card(card_w, h, P(26), C("cream"), C("navy"), P(3), C("navy"), off)
    cd = ImageDraw.Draw(card)
    y = top
    if pos:
        pill = pill_sprite(pos, C("navy"), C("yellow"), latin_size=13)
        card.paste(pill, (int((card_w - pill.size[0]) / 2), y), pill)
        y += P(26) + P(16)
    for line in lines:
        marker_text(cd, line, card_w / 2, y + lh / 2, font)
        y += lh
    if pron:
        cd.text((card_w / 2, y + P(8) + P(17)), pron, font=pron_font, fill=MUTED, anchor="mm")

    card_x, card_y = P(24), P(134)
    anims = [progress_bar(starts[0], starts, durations), Pop(card, card_x, card_y, delay=0.2)]
    logo = eg.build_logo_layer(starts[0])
    if logo:
        anims.append(logo)
    timeline["pops"].append(starts[0] + 0.2)

    hint_font = fit_text_font(conf["hint"], 600, P(25), P(300))
    hint_w = int(hint_font.getlength(conf["hint"])) + P(8)
    hint = Image.new("RGBA", (hint_w, P(40)), (0, 0, 0, 0))
    ImageDraw.Draw(hint).text((hint_w / 2, P(20)), conf["hint"], font=hint_font, fill=C("navy"), anchor="mm")
    hint_y = card_y + h + off + P(30)
    anims.append(Pop(hint, (eg.W - hint_w) / 2, hint_y, delay=1.1))

    anims.append(sparkle(card_x + card_w - P(16), card_y - P(4), 38, 0.55, 0.0))
    anims.append(sparkle(card_x + P(12), card_y + h - P(6), 28, 0.8, 2.0))

    start = conf["countdown_start"]
    digits = eg.CONFIG["countdown"]["digits"]
    anims.append(countdown(eg.W / 2, P(530), start, digits))
    timeline["countdown"] = (starts[0] + start, len(digits))
    return eg.Scene(static, anims, durations[0])


def stack_cards(kind, texts, labels, top_units, bottom_units, scene_idx, starts, durations, timeline, extra):
    """Builds the cards for scene 2 or 3 and lays them out. Returns anims, first card rectangle."""
    gap = P(20)
    avail = P(bottom_units - top_units)
    n = len(texts)
    max_h = (avail - gap * (n - 1)) // n - P(6) if n > 1 else min(avail - P(6), P(330))
    base_sizes = {("meaning", False): 34, ("meaning", True): 38, ("example", False): 30, ("example", True): 34}
    built = []
    for text, label in zip(texts, labels):
        start_size = base_sizes[(kind, has_deva(text))] + (4 if n == 1 else 0)
        built.append(build_card(kind, text, label, max_h, start_size))
    total = sum(b[2] for b in built) + gap * (n - 1)
    spare = max(0, (avail - total) / 2)
    y = P(top_units) + (spare if n == 1 else min(spare, P(40)))
    anims, first_rect = [], None
    delay = 0.2
    for plain, hl, h in built:
        x = P(24)
        anims.append(Pop(plain, x, y, delay=delay))
        timeline["pops"].append(starts[scene_idx] + delay)
        if hl is not None:
            anims.append(wipe_overlay(hl, x, y, delay + 0.9))
        if first_rect is None:
            first_rect = (x, y, plain.size[0], plain.size[1])
        y += h + gap
        delay += 1.3
    return anims, first_rect


def header(static, word):
    d = ImageDraw.Draw(static)
    font = fit_text_font(word, 700, P(36), P(280))
    marker_text(d, word, eg.W / 2, P(80), font)


def build_meaning_scene(row, base, durations, starts, timeline):
    conf = cfg()
    static = base.copy()
    header(static, row["word"])
    texts = [t for t in (row["meaning"], row["meaning_hi"]) if t]
    labels = [conf["labels"]["meaning_hi" if has_deva(t) else "meaning_en"] for t in texts]
    anims, rect = stack_cards("meaning", texts, labels, 128, 585, 1, starts, durations, timeline, None)
    anims.insert(0, progress_bar(starts[1], starts, durations))
    logo = eg.build_logo_layer(starts[1])
    if logo:
        anims.append(logo)
    anims.append(sparkle(rect[0] + rect[2] - P(20), rect[1] - P(2), 34, 0.6))
    timeline["dings"].append(starts[1] + 0.1)
    return eg.Scene(static, anims, durations[1])


def build_example_scene(row, base, durations, starts, timeline):
    conf = cfg()
    static = base.copy()
    header(static, row["word"])
    texts = []
    for t in (row["example"], row["example_hi"]):
        if t:
            texts.append(auto_mark(t, row["word"]) if not has_deva(t) else t)
    labels = [conf["labels"]["example_hi" if has_deva(t) else "example_en"] for t in texts]
    anims, rect = [], None
    if texts:
        anims, rect = stack_cards("example", texts, labels, 128, 505, 2, starts, durations, timeline, None)
    anims.insert(0, progress_bar(starts[2], starts, durations))
    logo = eg.build_logo_layer(starts[2])
    if logo:
        anims.append(logo)
    if rect:
        anims.append(sparkle(rect[0] + rect[2] - P(20), rect[1] - P(2), 34, 0.6))
    timeline["dings"].append(starts[2] + 0.1)

    FOLLOW_Y = P(518)        # high enough that the bouncing icons stay clear of the bottom frame line
    delay = max(1.6 if texts else 0.4, durations[2] - conf["tail_seconds"] - 0.3)
    follow, icons = eg.build_social_follow_block(eg.CONFIG.get("branding", {}), origin=(P(24), FOLLOW_Y), delay=delay)
    anims.append(Pop(follow, (eg.W - follow.size[0]) / 2, FOLLOW_Y, delay=delay, pulse=True))
    if icons is not None:
        anims.append(icons)
    timeline["chimes"].append(starts[2] + delay)
    return eg.Scene(static, anims, durations[2])


TIMELINE = {}


def build_scenes(row, base):
    conf = cfg()
    meaning_texts = [t for t in (row["meaning"], row["meaning_hi"]) if t]
    example_texts = [t for t in (row["example"], row["example_hi"]) if t]
    durations = [
        conf["word_scene_seconds"],
        reading_time(meaning_texts),
        (reading_time(example_texts) if example_texts else 2.0) + conf["tail_seconds"],
    ]
    if row.get("_tts_durations"):
        durations = [max(current, spoken) for current, spoken in zip(durations, row["_tts_durations"])]
    starts = [0.0, durations[0], durations[0] + durations[1]]
    TIMELINE.clear()
    TIMELINE.update({
        "pops": [], "dings": [], "chimes": [], "countdown": (0, 0),
        "durations": durations, "starts": starts, "tts_parts": row.get("_tts_layout", []),
        "voice_settings": row.get("_voice_settings"),
    })
    return [
        build_word_scene(row, base, durations, starts, TIMELINE),
        build_meaning_scene(row, base, durations, starts, TIMELINE),
        build_example_scene(row, base, durations, starts, TIMELINE),
    ]


# ---------------------------------------------------------------- audio


def plan_word_voice(durations, starts):
    """Voice plan for the three scenes. Every clip's time is turned into an absolute time in the
    video (scene start + at, or scene end - at for negative values), then the engine plans them."""
    settings = TIMELINE.get("voice_settings") or eg.voice_settings("word", WORD_VOICE_DEFAULTS)
    scenes = {name: (st, ln) for name, st, ln in zip(("word", "meaning", "example"), starts, durations)}
    clips = []
    for c in settings.get("clips", []):
        if not isinstance(c, dict):
            continue
        st, ln = scenes.get(str(c.get("scene", "word")).lower(), scenes["word"])
        item = {"file": c.get("file"), "scene": "question"}
        scene = str(c.get("scene", "word")).lower()
        has_narration = any(part.get("scene") == scene for part in TIMELINE.get("tts_parts", []))
        if (has_narration and scene in ("meaning", "example") and "end_at" in c
                and c.get("_tts_phrase_key", c.get("file")) != "outro"):
            item["at"] = st + 0.15
        elif "end_at" in c:
            e = float(c["end_at"])
            item["end_at"] = st + (ln + e if e < 0 else e)
        else:
            a = float(c.get("at", 0.0))
            item["at"] = st + (ln + a if a < 0 else a)
        clips.append(item)
    for part in TIMELINE.get("tts_parts", []):
        scene_start = scenes[part["scene"]][0]
        clips.append({"file": part["path"], "scene": "question", "at": scene_start + part["at"]})
    return eg.plan_voice(dict(settings, clips=clips), sum(durations), 0.0)


def attach_word_tts(row):
    if NO_TTS or tts_helper is None or not cfg().get("voice", {}).get("enabled", True):
        return
    opts = tts_helper.for_video(tts_helper.settings(eg.CONFIG, "word"))
    if not opts.get("enabled", True):
        return
    voice = eg.voice_settings("word", WORD_VOICE_DEFAULTS)
    phrases = {}
    for clip in voice.get("clips", []):
        if not isinstance(clip, dict) or not clip.get("file"):
            continue
        key = os.path.splitext(os.path.basename(str(clip["file"])))[0]
        phrases[key] = opts.get("phrases", {}).get(key, key)
    row["_voice_settings"] = tts_helper.apply_phrase_audio(
        voice, tts_helper.synthesize_phrases(opts, phrases)
    )
    parts = []
    for scene, values, flag in (
        ("word", [row.get("word", "")], "read_word"),
        ("meaning", [row.get("meaning", ""), row.get("meaning_hi", "")], "read_meaning"),
        ("example", [row.get("example", ""), row.get("example_hi", "")], "read_example"),
    ):
        if not opts.get(flag):
            continue
        for text in values:
            if text:
                path = tts_helper.speak(text, opts)
                if path:
                    parts.append({"scene": scene, "path": path})
    row["_tts_parts"] = parts


def prepare_word_tts_timing(row):
    parts = row.get("_tts_parts") or []
    durations = [cfg()["word_scene_seconds"],
                 reading_time([t for t in (row["meaning"], row["meaning_hi"]) if t]),
                 (reading_time([t for t in (row["example"], row["example_hi"]) if t])
                  if row["example"] or row["example_hi"] else 2.0) + cfg()["tail_seconds"]]
    if not parts:
        row["_tts_durations"] = durations
        row["_tts_layout"] = []
        return
    layout, scene_ends = [], dict(zip(("word", "meaning", "example"), durations))
    settings = row.get("_voice_settings") or eg.voice_settings("word", WORD_VOICE_DEFAULTS)
    folder = str(settings.get("folder", ""))
    folder = folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))
    gap = float(tts_helper.settings(eg.CONFIG, "word").get("gap", 0.2)) if tts_helper else 0.2
    for scene in ("word", "meaning", "example"):
        scene_parts = [p for p in parts if p["scene"] == scene]
        if not scene_parts:
            continue
        cue_end = 0.0
        for clip in settings.get("clips", []):
            if not isinstance(clip, dict) or str(clip.get("scene", "word")).lower() != scene:
                continue
            if clip.get("_tts_phrase_key", clip.get("file")) == "outro":
                continue
            audio = eg.load_voice_clip(folder, clip.get("file"))
            if not audio:
                continue
            _, seconds = audio
            if scene in ("meaning", "example") and "end_at" in clip:
                clip_start = 0.15
            elif "end_at" in clip:
                end_at = float(clip["end_at"])
                clip_start = durations[("word", "meaning", "example").index(scene)] + end_at - seconds
            else:
                clip_start = float(clip.get("at", 0.0))
            cue_end = max(cue_end, clip_start + seconds)
        at = max(0.2, cue_end + gap)
        for part in scene_parts:
            data = eg.decode_voice_file(part["path"])
            if data is None:
                continue
            seconds = len(data) / eg.SAMPLE_RATE
            layout.append(dict(part, at=at))
            at += seconds + gap
        scene_ends[scene] = max(scene_ends[scene], at - gap + 0.35)
    if any(part["scene"] == "word" for part in layout):
        countdown_end = scene_ends["word"]
        cfg()["countdown_start"] = max(float(cfg()["countdown_start"]), countdown_end + 0.35)
        digits = len(eg.CONFIG["countdown"]["digits"])
        scene_ends["word"] = max(scene_ends["word"], cfg()["countdown_start"] + digits + 0.5)
    if any(p["scene"] == "example" for p in layout):
        speech_end = scene_ends["example"] - 0.35
        outro = next((c for c in settings.get("clips", [])
                      if isinstance(c, dict)
                      and c.get("_tts_phrase_key", c.get("file")) == "outro"), None)
        if outro:
            audio = eg.load_voice_clip(folder, outro.get("file"))
            if audio:
                _, seconds = audio
                if "end_at" in outro:
                    end_at = float(outro["end_at"])
                    scene_ends["example"] = max(scene_ends["example"],
                                                speech_end + gap + seconds - end_at)
                else:
                    at = float(outro.get("at", 0.0))
                    if at < 0:
                        scene_ends["example"] = max(scene_ends["example"], speech_end + gap - at)
        scene_ends["example"] = max(scene_ends["example"], speech_end + cfg()["tail_seconds"] + 0.3)
    row["_tts_durations"] = [scene_ends[name] for name in ("word", "meaning", "example")]
    row["_tts_layout"] = layout


def build_audio(path):
    audio = eg.CONFIG["audio"]
    durations, starts = TIMELINE["durations"], TIMELINE["starts"]
    sr = eg.SAMPLE_RATE
    buf = np.zeros(int((sum(durations) + 0.5) * sr))
    vol = audio["volume"]
    voice = plan_word_voice(durations, starts)
    if voice["on"]:
        vol = vol * voice["scale"]                                             # the voice leads, beeps sit underneath

    for t in TIMELINE["pops"]:
        eg.add_tone(buf, t, 520, 0.08, vol * 0.25, decay=40)
    c_start, c_count = TIMELINE["countdown"]
    if c_count:
        if audio.get("riser", True):
            eg.add_riser(buf, c_start, c_count, 220, 880, vol * 0.18)
        if audio.get("clock_ticks", True):
            for k in range(c_count * 2):
                eg.add_tone(buf, c_start + 0.5 * k + 0.25, 1900 if k % 2 == 0 else 1500, 0.05, vol * 0.3, decay=120)
        for i, hz in enumerate(audio["tick_hz"][:c_count]):
            eg.add_tone(buf, c_start + i, hz, 0.18, vol * 0.7, decay=14)
    if audio.get("whoosh", True):
        for k in (0, 1):
            eg.add_whoosh(buf, starts[k] + durations[k] - 0.5, 0.5, vol * 0.45)
    if not voice["on"]:                                                        # the voice replaces the dings
        for t in TIMELINE["dings"]:
            eg.add_tone(buf, t, 1046.5, 0.5, vol * 0.6, decay=6)
            eg.add_tone(buf, t + 0.1, 1568.0, 0.6, vol * 0.5, decay=6)
    for t in TIMELINE["chimes"]:
        for k, hz in enumerate((1318.5, 1568.0, 2093.0)):
            eg.add_tone(buf, t + 0.08 * k, hz, 0.35, vol * 0.35, decay=9)

    eg.mix_music_ducked(buf, float(sum(durations)), script_name="word", plan=voice)
    eg.add_voice(buf, voice)

    peak = float(np.max(np.abs(buf)))
    if peak > 0.95:
        buf = buf * (0.95 / peak)
    pcm = (np.clip(buf, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes(pcm.tobytes())


# ---------------------------------------------------------------- main


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "word"


def main():
    default_input = os.path.join(PROJECT_ROOT, "Input", "WordMeaning", "word_meaning.csv")
    default_output = os.path.join(PROJECT_ROOT, "Output", "WordMeaning")
    parser = argparse.ArgumentParser(description="Generate word-meaning-example videos (English and Hindi).")
    parser.add_argument("--input", default=None, help="Local CSV file or Google Sheet CSV export URL (skips the config sheet).")
    parser.add_argument("--output", default=default_output, help="Folder for generated MP4 files.")
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"), help="JSON file with your settings and sheet link.")
    parser.add_argument("--fonts", default=None, help="Folder with the .ttf files (default: project fonts folder).")
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
    parser.add_argument("--force", action="store_true", help="Remake videos that already exist.")
    parser.add_argument("--only", default=None, help="Only this word (or several, separated by commas).")
    parser.add_argument("--limit", type=int, default=None, help="Only the first N rows.")
    parser.add_argument("--style-start", type=int, default=0, help="Which style the cycle starts on (0 = first).")
    parser.add_argument("--no-tts", action="store_true", help="Do not generate voice with edge-tts.")
    args = parser.parse_args()
    global NO_TTS
    NO_TTS = args.no_tts

    if not os.path.isabs(args.output):
        args.output = os.path.abspath(os.path.join(PROJECT_ROOT, args.output))
    if not os.path.isabs(args.config):
        args.config = os.path.abspath(os.path.join(PROJECT_ROOT, args.config))

    config = eg.apply_script_overrides(eg.load_config(args.config), "word")
    config["word"] = eg.deep_merge(copy.deepcopy(WORD_DEFAULTS), config.get("word", {}))
    eg.configure(config)
    eg.FONT_DIRS.insert(0, args.fonts or os.path.join(PROJECT_ROOT, config["fonts_dir"]))

    text, source = load_csv_text(args, config["word"])
    rows = read_rows(text)
    if not rows:
        raise SystemExit("No rows with a word were found. Row 1 must hold the headers (word, meaning, ...).")
    print(f"Read {len(rows)} word(s) from {source}.")
    if args.only:
        wanted = {slug(x) for x in args.only.split(",")}
        rows = [r for r in rows if slug(r["word"]) in wanted]
    if args.limit:
        rows = rows[: args.limit]
    for row in rows:
        check_row(row)

    has_hindi = any(has_deva(v) for r in rows for v in r.values() if isinstance(v, str))
    if has_hindi and not features.check("raqm"):
        raise SystemExit(
            "\nHindi text requires Pillow with RAQM support (libraqm/HarfBuzz) to shape "
            "Devanagari conjuncts correctly. This Pillow build does not include it, so "
            "Hindi output would be incorrect.\n"
            "Install a Pillow build with RAQM support, then confirm it with:\n"
            '  python -c "from PIL import features; print(features.check(\'raqm\'))"\n'
            "The command must print True."
        )

    os.makedirs(args.output, exist_ok=True)
    styles, mode = eg.get_styles(config, "word")
    base_cache, last = {}, None
    base_countdown = float(config["word"]["countdown_start"])
    print(f"Styles loaded: {[s.get('name') for s in styles]} (mode: {mode})")
    def apply_style(row):
        """Pick this row's style, switch the colours/branding to it and return its background."""
        nonlocal last
        if not styles:
            eg.configure(config)
            return base_cache.setdefault(None, eg.make_base())
        # cycle mode uses the row's place in the sheet, so a word keeps its style on later runs
        position = row["_line"] - 2 + args.style_start
        idx = eg.pick_style_index(len(styles), position, mode, last)
        last = idx
        style = styles[idx]
        eg.configure(eg.build_style_config(config, style))
        if idx not in base_cache:
            base_cache[idx] = eg.make_base()                 # background cached per style
        print(f"{row['word']}: style '{style.get('name', idx)}'")
        return base_cache[idx]

    used, made, skipped = set(), 0, 0
    for index, row in enumerate(rows, 1):
        name = slug(row["word"])
        if name in used:
            name = f"{name}-{index}"
        used.add(name)
        if args.preview:
            base = apply_style(row)
            eg.CONFIG["word"]["countdown_start"] = base_countdown
            attach_word_tts(row)
            prepare_word_tts_timing(row)
            scenes = build_scenes(row, base)
            times = [eg.CONFIG["word"]["countdown_start"] + 0.6,
                     TIMELINE["durations"][1] - 0.2, TIMELINE["durations"][2] - 0.2]
            for k, (scene, t, tag) in enumerate(zip(scenes, times, ("word", "meaning", "example")), 1):
                path = os.path.join(args.output, f"preview_{name}_{k}_{tag}.png")
                scene.render(t).save(path)
                print(f"Created: {path}")
            continue
        path = os.path.join(args.output, f"word_{name}.mp4")
        if os.path.exists(path) and not args.force:
            print(f"Skipped (already made): {path}")
            skipped += 1
            continue
        base = apply_style(row)
        eg.CONFIG["word"]["countdown_start"] = base_countdown
        attach_word_tts(row)
        prepare_word_tts_timing(row)
        eg.make_video(row, path, base, scenes_fn=build_scenes, audio_fn=build_audio)
        print(f"Created: {path}  ({sum(TIMELINE['durations']):.1f} s)")
        made += 1

    if not args.preview:
        print(f"\nDone: {made} made, {skipped} skipped.")
    if eg.MISSING_FONTS:
        print("\nNote: font files not found for: " + ", ".join(sorted(eg.MISSING_FONTS)) +
              ". A plain system font was used. See the top of this file for the .ttf names.")


if __name__ == "__main__":
    main()