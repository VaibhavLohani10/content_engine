"""
English Shorts Generator - multi-style edition
Creates 9:16 (1080x1920) quiz videos from every row of quiz_questions.csv.

Flow of each video (about 12.5 seconds):
  1. Question   - label, sentence with a blank, options A/B/C slide in, 3-2-1 counter
  2. Explanation - correct answer in green, then a "WHY?" card, then a follow line

STYLES: config.json -> "english" -> "styles" is a list of looks (colors, background pattern,
logo corner). Every video uses one of them:
    "style_mode": "cycle"   video 1 = style 1, video 2 = style 2 ... then back to style 1
    "style_mode": "random"  a random style per video (never the same one twice in a row)
Background patterns: dots, grid, diagonal, plus, checker, waves, zigzag, rings, none

CSV columns (header row required):
    question, option_a, option_b, option_c, correct_option, explanation
    example      (optional) a full sentence shown under the explanation
Wrap a word in *stars* to mark it:
    explanation: With she, he or it, add *-s* to the verb.   -> yellow highlight
    example:     She *goes* to school every day.             -> green underline

Install:
    python -m pip install pillow numpy
    ffmpeg must be on your PATH (needed for audio and H.264 encoding)
        Windows: winget install ffmpeg      Mac: brew install ffmpeg

Fonts (free, from fonts.google.com) - put the .ttf files in a "fonts" folder:
    Bebas Neue   -> BebasNeue-Regular.ttf
    Fredoka      -> Fredoka-Medium.ttf, Fredoka-SemiBold.ttf, Fredoka-Bold.ttf
                    (or the single variable file Fredoka[wdth,wght].ttf)
    Poppins      -> Poppins-Bold.ttf, Poppins-ExtraBold.ttf
Without them the script still runs, using a plain system bold font.

Run:
    python english_short_generator.py
    python english_short_generator.py --input quiz_questions.csv --output videos
    python english_short_generator.py --preview            (writes two PNG stills per row, fast)
    python english_short_generator.py --style-start 2      (cycle begins at the 3rd style)
    python english_short_generator.py --no-tts             (skip generated speech)
Optional speech uses edge-tts (install with `python -m pip install edge-tts`); the first run needs
internet access and generated clips are cached in Audio/TTS.
"""
import argparse
import bisect
import copy
import csv
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import wave
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageSequence

try:
    import tts_helper
except ImportError:
    tts_helper = None

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, ".."))

# Everything is laid out on a 360 x 640 grid and scaled up to the video size.
GRID_W, GRID_H = 360, 640
RISE_SECONDS = 0.5        # how long an element takes to slide / fade in
RISE_DISTANCE = 20        # grid units an element travels while sliding in

DEFAULT_CONFIG = {
    "video": {
        "width": 1080,               # height is always width * 16 / 9
        "fps": 30,
        "durations": [6.0, 6.5],     # [question scene, explanation scene] in seconds
    },
    "countdown": {
        "start_at": 2.5,             # seconds into the question scene when 3 appears
        "digits": [3, 2, 1],
    },
    "audio": {
        "enabled": True,
        "volume": 0.7,
        "music_dir": "Audio/General",
        "music_volume": 0.42,
        "music_fade_in": 1.0,
        "music_fade_out": 1.4,
        "tick_hz": [660, 740, 880],  # one beep per countdown digit
        "clock_ticks": True,         # soft tick-tock every half second during the countdown
        "riser": True,               # quiet rising tone that builds tension under the countdown
        "whoosh": False,             # remove the harsh swoosh transition
        "transition_voice": True,    # soft ta-na style vocal-like transition
    },
    "branding": {
        "title": "ENGLISH QUIZ",
        "instruction": "Choose the correct word",
        "answer_label": "ANSWER",
        "why_label": "WHY?",
        "follow_text": "Follow for a new question every day",
        "follow_title": "FOLLOW US",
        # Animated logo: an animated .webp / .gif / .png. Leave the path empty to pick one up
        # automatically from the branding folder (a name with "logo", "brand" or "playful";
        # files with "animated" in the name win over still images).
        "logo_path": "",
        "logo_opacity": 1.0,
        "logo_corner": "top-center",     # top-center, top-left, top-right, bottom-left, bottom-center, bottom-right
        "logo_size": 38,                 # largest width / height in grid units (the grid is 360 x 640)
        "logo_center": None,             # optional [x, y] in grid units - overrides logo_corner
        "logo_loop_start": 0.8,          # seconds: after one full play the animation repeats from here
        "logo_loop_mode": "pingpong",    # pingpong (forward, back, forward...) | loop | hold
        # Animated social icons shown under FOLLOW US (leave the path empty to auto-detect "social" files)
        "social_path": "",
        "social_size": [220, 62],        # largest width, height in grid units
        "social_loop_start": 1.3,
        "social_loop_mode": "pingpong",
        "social": {"instagram": "IG", "youtube": "YT", "facebook": "f"},
    },
    "colors": {
        "navy": [20, 33, 61],
        "yellow": [255, 210, 63],
        "cream": [255, 243, 196],
        "green": [20, 128, 74],
        "white": [255, 255, 255],
        "option_text": [89, 57, 38],
        "dots": [243, 222, 154],
    },
    "fonts_dir": "fonts",
}


def deep_merge(base, extra):
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def apply_script_overrides(config, script_name):
    """Merge script-specific style/config overrides into the active config before rendering."""
    script_cfg = config.get(script_name, {})
    if not isinstance(script_cfg, dict):
        return config

    for key in ("background", "background_presets", "branding", "colors", "audio", "video", "countdown", "fonts_dir"):
        if key not in script_cfg:
            continue
        base = copy.deepcopy(DEFAULT_CONFIG.get(key, {})) if key in DEFAULT_CONFIG else {}
        config[key] = deep_merge(base, copy.deepcopy(script_cfg[key]))
    return config


def normalize_google_sheet_csv_url(url):
    """Turn a Google Sheets edit URL into a direct CSV export URL."""
    u = str(url or "").strip()
    if not u:
        return u
    gid = re.search(r"[?&#]gid=(\d+)", u)
    if "/spreadsheets/d/e/" in u:
        base = u.split("?")[0].split("#")[0]
        base = re.sub(r"/pub(html)?$", "/pub", base)
        if not base.endswith("/pub"):
            base = base.rstrip("/") + "/pub"
        query = "output=csv" + (f"&gid={gid.group(1)}&single=true" if gid else "")
        return f"{base}?{query}"
    match = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", u)
    if match:
        return f"https://docs.google.com/spreadsheets/d/{match.group(1)}/export?format=csv&gid={gid.group(1) if gid else 0}"
    return u


# ---------------------------------------------------------------- animated brand assets

ASSET_EXTS = {".webp": 0, ".gif": 1, ".png": 2, ".apng": 2, ".jpg": 3, ".jpeg": 3}
_NOTES = set()


def note_once(message):
    if message not in _NOTES:
        _NOTES.add(message)
        print(message)


@lru_cache(maxsize=None)
def find_branding_asset(kind, explicit=""):
    """Path of the logo ('logo') or the social icons ('social'), or '' when none exists.

    A path from config.json wins. Otherwise the branding folder is searched, and animated
    files (name contains 'animated') are preferred over still images, .webp over .gif over .png.
    """
    if explicit:
        path = explicit if os.path.isabs(explicit) else os.path.abspath(os.path.join(PROJECT_ROOT, explicit))
        if os.path.exists(path):
            return path
        note_once(f"Note: {explicit} was not found - looking in the branding folder instead.")

    best = None
    for folder in (os.path.join(PROJECT_ROOT, "branding"), os.path.join(PROJECT_ROOT, "branding", "social")):
        if not os.path.isdir(folder):
            continue
        in_social_folder = os.path.basename(folder).lower() == "social"
        for name in os.listdir(folder):
            stem, ext = os.path.splitext(name.lower())
            if ext not in ASSET_EXTS:
                continue
            is_social = in_social_folder or "social" in stem
            if (kind == "social") != is_social:
                continue
            if kind == "logo" and not any(word in stem for word in ("logo", "brand", "playful")):
                continue
            rank = (0 if "animated" in stem else 1, ASSET_EXTS[ext], stem)
            if best is None or rank < best[0]:
                best = (rank, os.path.join(folder, name))
    return best[1] if best else ""


def resolve_branding_asset(kind, candidates=None):
    """Backwards-compatible helper used by older scripts/tests.

    `kind` can be 'logo' or a social network name such as 'instagram'; `candidates` is a list of
    possible file paths and URLs to try first, then the standard branding-folder lookup is used.
    """
    if candidates is None:
        candidates = []
    if isinstance(candidates, str):
        candidates = [candidates]

    kind_name = str(kind or "").lower()
    if kind_name in {"social", "instagram", "youtube", "facebook"}:
        kind_name = "social"

    for candidate in candidates:
        if not candidate:
            continue
        path = candidate if os.path.isabs(str(candidate)) else os.path.abspath(os.path.join(PROJECT_ROOT, str(candidate)))
        if os.path.exists(path):
            return path

    return find_branding_asset(kind_name, "")


def load_visible_brand_frame(path):
    """Return the first non-transparent frame of a brand asset as an RGBA image."""
    if not path:
        return None
    try:
        with Image.open(path) as img:
            frames = [frame.copy().convert("RGBA") for frame in ImageSequence.Iterator(img)]
    except Exception:
        return None
    if not frames:
        return None
    for frame in frames:
        if frame.getchannel("A").getbbox():
            return frame
    return frames[0]


class Animation:
    """Every frame of an animated .webp / .gif / .png plus the time each frame starts."""

    def __init__(self, frames, durations):
        self.frames = frames
        self.starts, t = [], 0.0
        for duration in durations:
            self.starts.append(t)
            t += duration
        self.total = t

    @property
    def animated(self):
        return len(self.frames) > 1

    def frame_at(self, t, loop_start=0.0, mode="pingpong"):
        """Frame to show `t` seconds after the animation started.

        The first play runs start to end. After that the part from `loop_start` onward repeats
        (mode 'loop'), plays forward and back (mode 'pingpong', no visible jump), or freezes ('hold').
        """
        if not self.animated:
            return self.frames[0]
        if t >= loop_start:
            span = max(self.total - loop_start, 0.05)
            if mode == "hold":
                t = min(t, self.total - 1e-3)
            elif mode == "loop":
                t = loop_start + (t - loop_start) % span
            else:
                u = (t - loop_start) % (2 * span)
                t = loop_start + (u if u <= span else 2 * span - u)
        t = min(max(t, 0.0), self.total - 1e-6)
        return self.frames[max(bisect.bisect_right(self.starts, t) - 1, 0)]


def load_animation(path):
    """Read all frames, then crop them to the area the animation really uses (no empty margins)."""
    try:
        image = Image.open(path)
    except Exception as err:
        note_once(f"Note: could not open {path} ({err}).")
        return None
    frames, durations = [], []
    for frame in ImageSequence.Iterator(image):
        durations.append(max(int(frame.info.get("duration") or 40), 20) / 1000.0)
        frames.append(frame.convert("RGBA"))
    box = None
    for frame in frames:
        found = frame.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
        if found:
            box = found if box is None else (min(box[0], found[0]), min(box[1], found[1]),
                                             max(box[2], found[2]), max(box[3], found[3]))
    if box is None:
        return None
    return Animation([frame.crop(box) for frame in frames], durations)


@lru_cache(maxsize=None)
def get_brand_animation(path, box_w, box_h, opacity):
    """Load once, then resize every frame to fit inside box_w x box_h pixels (aspect ratio kept)."""
    animation = load_animation(path)
    if animation is None:
        return None
    first = animation.frames[0]
    ratio = min(box_w / first.width, box_h / first.height)
    size = (max(1, round(first.width * ratio)), max(1, round(first.height * ratio)))
    frames = []
    for frame in animation.frames:
        frame = frame.resize(size, Image.LANCZOS)
        if opacity < 1.0:
            frame.putalpha(frame.getchannel("A").point(lambda v: int(v * opacity)))
        frames.append(frame)
    animation.frames = frames
    return animation


def load_config(path="config.json"):
    config = copy.deepcopy(DEFAULT_CONFIG)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            deep_merge(config, json.load(handle))
    else:
        print(f"Note: config file not found at {path} - using built-in defaults.")
    durations = config["video"]["durations"]
    if not (isinstance(durations, list) and len(durations) == 2 and all(d > 0 for d in durations)):
        print("Note: video.durations must be two numbers now (question, explanation). Using defaults.")
        config["video"]["durations"] = list(DEFAULT_CONFIG["video"]["durations"])
    return config


CONFIG = {}
W = H = 1080
S = 3.0
COL = {}


def configure(config):
    """Set the module-level size and colours from the config."""
    global CONFIG, W, H, S, COL
    CONFIG = config
    W = int(config["video"]["width"])
    S = W / GRID_W
    H = int(round(GRID_H * S))
    COL = {name: tuple(value) for name, value in config["colors"].items()}


def P(value):
    """Grid units -> pixels."""
    return int(round(value * S))


# ---------------------------------------------------------------- fonts

FONT_SPECS = {
    "bebas": {
        "static": {400: ["BebasNeue-Regular.ttf"]},
        "variable": [],
    },
    "fredoka": {
        "static": {
            500: ["Fredoka-Medium.ttf"],
            600: ["Fredoka-SemiBold.ttf"],
            700: ["Fredoka-Bold.ttf"],
        },
        "variable": ["Fredoka[wdth,wght].ttf", "Fredoka-VariableFont_wdth,wght.ttf", "Fredoka-Variable.ttf"],
    },
    "poppins": {
        "static": {700: ["Poppins-Bold.ttf"], 800: ["Poppins-ExtraBold.ttf"]},
        "variable": [],
    },
}

SYSTEM_BOLD = [
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

FONT_DIRS = [os.path.join(HERE, "fonts")]
MISSING_FONTS = set()


def find_ffmpeg_executable():
    """Return the most likely FFmpeg binary in PATH or common Windows install locations."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return ffmpeg

    candidates = [
        r"C:\Program Files\FFmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\Gyan\FFmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path

    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        packages_root = os.path.join(local_appdata, "Microsoft", "WinGet", "Packages")
        if os.path.isdir(packages_root):
            for root, _, files in os.walk(packages_root):
                if "ffmpeg.exe" in files:
                    full = os.path.join(root, "ffmpeg.exe")
                    if "Gyan" in full or "FFmpeg" in full:
                        return full

    robot_path = r"C:\Program Files\UiPathPlatform\Robot\26.0.204-cloud.25540\ffmpeg\ffmpeg.exe"
    if os.path.isfile(robot_path):
        return robot_path
    return None


def _find(names):
    for folder in FONT_DIRS:
        for name in names:
            path = os.path.join(folder, name)
            if os.path.exists(path):
                return path
    return None


@lru_cache(maxsize=None)
def get_font(family, weight, size, layout_engine=None):
    size = max(8, int(round(size)))
    spec = FONT_SPECS[family]

    statics = {w: _find(names) for w, names in spec["static"].items()}
    statics = {w: p for w, p in statics.items() if p}
    if statics:
        nearest = min(statics, key=lambda w: abs(w - weight))
        return ImageFont.truetype(statics[nearest], size, layout_engine=layout_engine)

    variable = _find(spec["variable"])
    if variable:
        font = ImageFont.truetype(variable, size, layout_engine=layout_engine)
        try:
            values = []
            for axis in font.get_variation_axes():
                name = axis["name"]
                name = name.decode() if isinstance(name, bytes) else str(name)
                if "weight" in name.lower():
                    values.append(min(max(weight, axis["minimum"]), axis["maximum"]))
                else:
                    values.append(axis["default"])
            font.set_variation_by_axes(values)
        except Exception:
            pass
        return font

    MISSING_FONTS.add(family)
    for path in SYSTEM_BOLD:
        if os.path.exists(path):
            return ImageFont.truetype(path, size, layout_engine=layout_engine)
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


# ---------------------------------------------------------------- drawing helpers


def rounded_sprite(w, h, radius, fill, outline=None, border=0, ss=3):
    """Anti-aliased rounded rectangle on a transparent background."""
    big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius * ss, fill=outline or fill)
    if outline:
        d.rounded_rectangle(
            (border * ss, border * ss, w * ss - 1 - border * ss, h * ss - 1 - border * ss),
            max(radius - border, 0) * ss,
            fill=fill,
        )
    return big.resize((w, h), Image.LANCZOS)


def circle_sprite(diameter, fill, ss=3):
    big = Image.new("RGBA", (diameter * ss, diameter * ss), (0, 0, 0, 0))
    ImageDraw.Draw(big).ellipse((0, 0, diameter * ss - 1, diameter * ss - 1), fill=fill)
    return big.resize((diameter, diameter), Image.LANCZOS)


def spaced_text(d, text, cx, cy, font, spacing, fill):
    """Centered text with letter spacing (spacing in pixels)."""
    widths = [font.getlength(ch) for ch in text]
    total = sum(widths) + spacing * (len(text) - 1)
    x = cx - total / 2
    for ch, width in zip(text, widths):
        d.text((x, cy), ch, font=font, fill=fill, anchor="lm")
        x += width + spacing


def wrap_plain(text, font, max_w):
    words = str(text).split()
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if font.getlength(candidate) <= max_w or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def parse_marks(text):
    """'add *-s* to' -> word dicts; words between *stars* get mark=True."""
    words, mark, prev_space = [], False, True
    for chunk in re.split(r"(\*)", str(text)):
        if chunk == "*":
            mark = not mark
            continue
        if not chunk:
            continue
        first = True
        for piece in chunk.split():
            # punctuation right after a closing star ("*-s*.") stays attached to the word
            glue = first and bool(words) and not prev_space and not chunk[0].isspace()
            words.append({"t": piece, "mark": mark, "glue": glue})
            first = False
        prev_space = chunk[-1].isspace()
    return words


def fit_font(family, weight, size, text, max_w, min_size=12):
    """Largest font (in pixels, starting at `size`) whose text fits in max_w."""
    while size > min_size:
        font = get_font(family, weight, size)
        if font.getlength(text) <= max_w:
            return font
        size -= 1
    return get_font(family, weight, min_size)


def wrap_words(words, font, font_mark, max_w):
    space = font.getlength(" ")
    lines, current, used = [], [], 0.0
    for word in words:
        f = font_mark if word["mark"] else font
        width = f.getlength(word["t"])
        gap = 0 if (not current or word["glue"]) else space
        if current and used + gap + width > max_w:
            lines.append(current)
            current, used, gap = [], 0.0, 0
        current.append(dict(word, x=used + gap, w=width))
        used += gap + width
    if current:
        lines.append(current)
    return lines


def draw_rich_line(d, line, x0, cy, font, font_mark, size, mode):
    """mode 'hl' puts a yellow box behind marked words, 'ul' underlines them in green."""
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
                d.rounded_rectangle((xa, cy - size * 0.58, xb, cy + size * 0.58), radius=size * 0.2, fill=COL["yellow"])
                i = j + 1
            else:
                i += 1
    for word in line:
        f = font_mark if word["mark"] else font
        d.text((x0 + word["x"], cy), word["t"], font=f, fill=COL["navy"], anchor="lm")
        if mode == "ul" and word["mark"]:
            thickness = max(3, int(size * 0.13))
            y = cy + size * 0.42
            d.rectangle((x0 + word["x"], y, x0 + word["x"] + word["w"], y + thickness), fill=COL["green"])


# ---------------------------------------------------------------- animation

def paste_sprite(frame, sprite, x, y, opacity=1.0):
    if opacity <= 0:
        return
    if opacity < 1.0:
        sprite = sprite.copy()
        table = [int(i * opacity) for i in range(256)]
        sprite.putalpha(sprite.getchannel("A").point(table))
    frame.paste(sprite, (int(round(x)), int(round(y))), sprite)


class Anim:
    """A pre-drawn sprite that slides up and fades in at `delay` seconds."""

    def __init__(self, sprite, x, y, delay=0.0, until=None, fade=True):
        self.sprite, self.x, self.y = sprite, x, y
        self.delay, self.until, self.fade = delay, until, fade

    def draw(self, frame, t):
        local = t - self.delay
        if local < 0 or (self.until is not None and t >= self.until):
            return
        if self.fade:
            p = min(1.0, local / RISE_SECONDS)
            eased = 1 - (1 - p) ** 3
            paste_sprite(frame, self.sprite, self.x, self.y + (1 - eased) * P(RISE_DISTANCE), eased)
        else:
            paste_sprite(frame, self.sprite, self.x, self.y)


class AnimatedSprite:
    """Plays a brand animation, centred on (cx, cy), starting `delay` seconds into the scene.

    `offset` is added to the clock so the animation can carry on from the previous scene
    instead of starting over.
    """

    def __init__(self, animation, cx, cy, delay=0.0, offset=0.0, loop_start=0.0, mode="pingpong"):
        self.animation, self.cx, self.cy = animation, cx, cy
        self.delay, self.offset, self.loop_start, self.mode = delay, offset, loop_start, mode

    def draw(self, frame, t):
        local = t - self.delay
        if local < 0:
            return
        sprite = self.animation.frame_at(local + self.offset, self.loop_start, self.mode)
        x = int(round(self.cx - sprite.width / 2))
        y = int(round(self.cy - sprite.height / 2))
        frame.paste(sprite, (x, y), sprite)


class Scene:
    def __init__(self, static, anims, duration):
        self.static, self.anims, self.duration = static, anims, duration

    def render(self, t):
        frame = self.static.copy()
        for anim in self.anims:
            anim.draw(frame, t)
        return frame


# ---------------------------------------------------------------- scenes

def brand_center(corner, w, h):
    """Centre (pixels) for a w x h brand sprite in the named corner, clear of the yellow frame."""
    corner = str(corner or "top-center").lower()
    margin = P(17)
    if "left" in corner:
        cx = margin + w / 2
    elif "right" in corner:
        cx = W - margin - w / 2
    else:
        cx = W / 2
    cy = H - margin - h / 2 if corner.startswith("bottom") else margin + h / 2
    return cx, cy


def build_logo_layer(scene_start=0.0):
    """The animated logo as a layer of the scene (None when no logo file exists).

    `scene_start` is the scene's start time in the video, so the logo keeps moving across scenes.
    """
    cfg = CONFIG["branding"]
    path = find_branding_asset("logo", cfg.get("logo_path") or "")
    if not path:
        note_once("Note: no logo file found in the branding folder - videos are made without one.")
        return None
    box = P(cfg.get("logo_size", 38))
    animation = get_brand_animation(path, box, box, float(cfg.get("logo_opacity", 1.0)))
    if animation is None:
        return None
    if not animation.animated:
        note_once(f"Note: {os.path.basename(path)} has only one frame, so the logo will not move. "
                  "Point logo_path at the animated .webp or .gif.")
    w, h = animation.frames[0].size
    if cfg.get("logo_center"):
        cx, cy = P(cfg["logo_center"][0]), P(cfg["logo_center"][1])
    else:
        cx, cy = brand_center(cfg.get("logo_corner"), w, h)
    return AnimatedSprite(animation, cx, cy, offset=scene_start,
                          loop_start=float(cfg.get("logo_loop_start", 0.8)),
                          mode=str(cfg.get("logo_loop_mode", "pingpong")))


# ---------------------------------------------------------------- background

def draw_pattern(img, kind, color):
    """Draw a repeating background pattern over the whole image."""
    d = ImageDraw.Draw(img)
    step = P(20)
    lw = max(1, P(0.8))

    if kind == "dots":
        ss, r = 4, 1.7 * S
        tile = Image.new("RGB", (step * ss, step * ss), img.getpixel((0, 0)))
        c = step * ss / 2
        ImageDraw.Draw(tile).ellipse((c - r * ss, c - r * ss, c + r * ss, c + r * ss), fill=color)
        tile = tile.resize((step, step), Image.LANCZOS)
        for y in range(0, H, step):
            for x in range(0, W, step):
                img.paste(tile, (x, y))
    elif kind == "grid":
        for x in range(0, W, step):
            d.line((x, 0, x, H), fill=color, width=lw)
        for y in range(0, H, step):
            d.line((0, y, W, y), fill=color, width=lw)
    elif kind == "diagonal":
        for k in range(-H, W, step):
            d.line((k, 0, k + H, H), fill=color, width=lw)
    elif kind == "plus":
        arm = P(3)
        for y in range(step // 2, H, step):
            for x in range(step // 2, W, step):
                d.line((x - arm, y, x + arm, y), fill=color, width=lw + 1)
                d.line((x, y - arm, x, y + arm), fill=color, width=lw + 1)
    elif kind == "checker":
        cell = P(24)
        for j, y in enumerate(range(0, H, cell)):
            for i, x in enumerate(range(0, W, cell)):
                if (i + j) % 2 == 0:
                    d.rectangle((x, y, x + cell - 1, y + cell - 1), fill=color)
    elif kind in ("waves", "zigzag"):
        row_gap, amp, period = P(22), P(3), P(20)
        for y in range(row_gap // 2, H, row_gap):
            pts = []
            for x in range(0, W + 4, 4):
                if kind == "waves":
                    off = math.sin(2 * math.pi * x / period) * amp
                else:
                    off = (abs((x % period) / period * 2 - 1) * 2 - 1) * amp
                pts.append((x, y + off))
            d.line(pts, fill=color, width=lw + 1)
    elif kind == "rings":
        r = P(3.5)
        for row, y in enumerate(range(step // 2, H, step)):
            shift = (step // 2) if row % 2 else 0
            for x in range(step // 2 + shift, W + step, step):
                d.ellipse((x - r, y - r, x + r, y + r), outline=color, width=lw + 1)
    # "none" or anything unknown: plain background


def make_base():
    """Create the branded page background from the active config (colors, pattern, frame)."""
    bg = copy.deepcopy(CONFIG.get("background", {}))
    preset_name = bg.get("preset")
    if preset_name:
        preset_map = CONFIG.get("background_presets", {})
        if isinstance(preset_map, dict) and preset_name in preset_map:
            bg = deep_merge(copy.deepcopy(preset_map[preset_name]), bg)

    base_color = COL.get(bg.get("base_color", "white"), COL["white"])
    dot_color = COL.get(bg.get("dot_color", "dots"), COL["dots"])
    band_color = COL.get(bg.get("band_color", "yellow"), COL["yellow"])
    outline = COL.get(bg.get("outline_color", "navy"), COL["navy"])

    # "pattern" is the new key; old configs with dot_pattern true/false still work
    pattern = bg.get("pattern") or ("dots" if bg.get("dot_pattern", True) else "none")

    img = Image.new("RGB", (W, H), base_color)
    draw_pattern(img, pattern, dot_color)

    d = ImageDraw.Draw(img)
    band = P(7)
    d.rectangle((0, 0, W, band), fill=band_color)
    d.rectangle((0, H - band, W, H), fill=band_color)
    d.rectangle((0, 0, band, H), fill=band_color)
    d.rectangle((W - band, 0, W, H), fill=band_color)
    if bg.get("show_border", True):
        inset = P(12)
        d.rounded_rectangle((inset, inset, W - inset - 1, H - inset - 1), radius=P(7),
                            outline=outline, width=max(2, P(1.7)))
    return img


def clean_option_text(value):
    text = str(value or "").strip()
    return re.sub(r"^[A-Ca-c](?:[.)]\s*|\s+)", "", text, count=1)


def build_question_scene(row, base):
    cfg_b = CONFIG["branding"]
    static = base.copy()
    d = ImageDraw.Draw(static)
    navy = COL["navy"]

    title_size = 28
    while title_size > 14:
        title_font = get_font("bebas", 400, P(title_size))
        spacing = 0.16 * P(title_size)
        title_w = sum(title_font.getlength(ch) for ch in cfg_b["title"]) + spacing * (len(cfg_b["title"]) - 1)
        if title_w <= P(300):
            break
        title_size -= 1
    spaced_text(d, cfg_b["title"], W / 2, P(67), title_font, spacing, navy)
    instruction_font = fit_font("bebas", 400, P(26), cfg_b["instruction"], P(300))
    pill_w = instruction_font.getlength(cfg_b["instruction"]) + P(28)
    pill_h = P(32)
    pill_x = W / 2 - pill_w / 2
    pill_y = P(95)
    d.rounded_rectangle((pill_x, pill_y, pill_x + pill_w, pill_y + pill_h), radius=P(12), fill=COL["yellow"], outline=navy, width=max(2, P(2)))
    d.text((W / 2, pill_y + pill_h / 2), cfg_b["instruction"], font=instruction_font, fill=navy, anchor="mm")

    # sentence with the blank, shrinking until it fits in three lines
    max_w = P(320)
    for size in range(40, 27, -2):
        font = get_font("fredoka", 700, P(size))
        lines = wrap_plain(row["question"], font, max_w)
        if len(lines) <= 3:
            break
    line_h = P(size * 1.15)
    for i, line in enumerate(lines):
        d.text((W / 2, P(140) + (i + 0.5) * line_h), line, font=font, fill=navy, anchor="mm")

    anims = []
    logo = build_logo_layer(0.0)
    if logo:
        anims.append(logo)
    options = [("A", clean_option_text(row["option_a"])), ("B", clean_option_text(row["option_b"])), ("C", clean_option_text(row["option_c"]))]
    card_w = P(312)
    text_x, text_w = P(57), P(234)
    option_gap = P(8)
    option_top = P(290)
    diameter = P(60)
    max_countdown_y = H - diameter - P(10)
    max_option_bottom = max_countdown_y - P(12)
    max_option_height = max_option_bottom - option_top
    option_layout = []
    for size in range(28, 11, -1):
        word_font = get_font("fredoka", 600, P(size))
        line_h = P(size * 1.15)
        candidate = []
        for letter, word in options:
            lines = wrap_plain(word, word_font, text_w)
            card_h = max(P(62), len(lines) * line_h + P(18))
            candidate.append((letter, lines, word_font, line_h, card_h))
        if sum(item[4] for item in candidate) + option_gap * (len(candidate) - 1) <= max_option_height:
            option_layout = candidate
            break
    if not option_layout:
        option_layout = candidate

    option_y = option_top
    for index, (letter, lines, word_font, line_h, card_h) in enumerate(option_layout):
        card = rounded_sprite(card_w, card_h, P(16), COL["cream"], navy, P(3))
        cd = ImageDraw.Draw(card)
        cd.text((P(21), card_h / 2), letter, font=get_font("fredoka", 700, P(26)), fill=navy, anchor="lm")
        first_line_y = card_h / 2 - (len(lines) - 1) * line_h / 2
        for line_index, line in enumerate(lines):
            cd.text((text_x, first_line_y + line_index * line_h), line, font=word_font,
                    fill=COL.get("option_text", (89, 57, 38)), anchor="lm")
        anims.append(Anim(card, P(24), option_y, delay=0.2 + 0.3 * index))
        option_y += card_h + option_gap

    # 3 - 2 - 1 counter
    start = CONFIG["countdown"]["start_at"]
    digits = CONFIG["countdown"]["digits"]
    countdown_y = min(max(P(530), option_y + P(4)), max_countdown_y)
    for i, digit in enumerate(digits):
        sprite = circle_sprite(diameter, navy)
        ImageDraw.Draw(sprite).text(
            (diameter / 2, diameter / 2 + P(1)), str(digit),
            font=get_font("poppins", 800, P(32)), fill=COL["yellow"], anchor="mm",
        )
        last = i == len(digits) - 1
        anims.append(Anim(
            sprite, W / 2 - diameter / 2, countdown_y,
            delay=start + i, until=None if last else start + i + 1, fade=(i == 0),
        ))
    return Scene(static, anims, CONFIG["video"]["durations"][0])


def correct_choice(row):
    options = {"A": clean_option_text(row["option_a"]), "B": clean_option_text(row["option_b"]), "C": clean_option_text(row["option_c"])}
    raw = row["correct_option"].strip()
    if raw.upper() in options:
        return raw.upper(), options[raw.upper()]
    for letter, text in options.items():
        if text.strip().lower() == raw.lower():
            return letter, text
    return "", raw


def build_why_card(explanation, example):
    inner_w = P(312 - 6 - 40)
    words = parse_marks(explanation)
    ex_words = parse_marks(example) if example else []

    for size in range(27, 17, -1):
        font = get_font("fredoka", 600, P(size))
        lines = wrap_words(words, font, font, inner_w)
        ex_size = round(size * 22 / 27)
        ex_font = get_font("fredoka", 500, P(ex_size))
        ex_bold = get_font("fredoka", 700, P(ex_size))
        ex_lines = wrap_words(ex_words, ex_font, ex_bold, inner_w) if ex_words else []
        line_h, ex_line_h = P(size * 1.25), P(ex_size * 1.35)
        height = P(25) + P(22) + P(14) + len(lines) * line_h + P(27)
        if ex_lines:
            height += P(14) + len(ex_lines) * ex_line_h
        if height <= P(280):
            break

    card = rounded_sprite(P(312), height, P(22), COL["cream"], COL["navy"], P(3))
    d = ImageDraw.Draw(card)
    label_font = get_font("poppins", 800, P(15))
    label = CONFIG["branding"]["why_label"]
    x = P(23)
    for ch in label:
        d.text((x, P(25) + P(11)), ch, font=label_font, fill=COL["navy"], anchor="lm")
        x += label_font.getlength(ch) + 0.14 * P(15)

    y = P(25) + P(22) + P(14)
    for i, line in enumerate(lines):
        draw_rich_line(d, line, P(23), y + (i + 0.5) * line_h, font, font, P(size), "hl")
    y += len(lines) * line_h
    if ex_lines:
        y += P(14)
        for i, line in enumerate(ex_lines):
            draw_rich_line(d, line, P(23), y + (i + 0.5) * ex_line_h, ex_font, ex_bold, P(ex_size), "ul")
    return card


def build_social_follow_block(cfg=None, origin=(0, 0), delay=0.0):
    """The FOLLOW US card plus the animated social icons.

    Returns (card, icons). `card` is a sprite holding the title; `icons` is an AnimatedSprite placed
    under the title, or None when no icon file exists (text badges are drawn on the card instead).
    `origin` is the pixel position of the card's top-left corner, `delay` when the card appears.
    """
    cfg = cfg or CONFIG.get("branding", {})
    card_w = P(312)
    card_h = P(96)
    card = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)

    title = str(cfg.get("follow_title", "FOLLOW US")).upper()
    title_font = fit_font("poppins", 700, P(19), title, P(200))
    d.text((card_w / 2, P(18)), title, font=title_font, fill=COL["navy"], anchor="mm")

    explicit = cfg.get("social_path") or ""
    if not explicit:                       # older configs listed one file per network
        for value in (cfg.get("social_icons") or {}).values():
            if value and os.path.exists(value if os.path.isabs(str(value)) else os.path.join(PROJECT_ROOT, str(value))):
                explicit = value
                break
    path = find_branding_asset("social", explicit)

    if path:
        size = cfg.get("social_size", [220, 62])
        animation = get_brand_animation(path, P(size[0]), P(size[1]), 1.0)
        if animation is not None:
            if not animation.animated:
                note_once(f"Note: {os.path.basename(path)} has only one frame, so the social icons will not move. "
                          "Point social_path at the animated .webp or .gif.")
            cx = origin[0] + card_w / 2
            cy = origin[1] + P(34) + P(size[1]) / 2          # centred in the space under the title
            icons = AnimatedSprite(animation, cx, cy, delay=delay + 0.15,
                                   loop_start=float(cfg.get("social_loop_start", 1.3)),
                                   mode=str(cfg.get("social_loop_mode", "pingpong")))
            return card, icons

    social = cfg.get("social", {"instagram": "IG", "youtube": "YT", "facebook": "f"})
    labels = [
        ("instagram", social.get("instagram", "IG"), COL["navy"]),
        ("youtube", social.get("youtube", "YT"), COL["navy"]),
        ("facebook", social.get("facebook", "f"), COL["navy"]),
    ]
    spacing = P(12)
    badge_w = P(38)
    total_w = len(labels) * badge_w + (len(labels) - 1) * spacing
    start_x = (card_w - total_w) / 2
    y = P(48)
    for key, label, color in labels:
        badge = Image.new("RGBA", (badge_w, badge_w), (0, 0, 0, 0))
        bd = ImageDraw.Draw(badge)
        bd.rounded_rectangle((0, 0, badge_w - 1, badge_w - 1), radius=P(10), fill=COL["yellow"], outline=color, width=max(2, P(2)))
        font = get_font("poppins", 800, P(15))
        bd.text((badge_w / 2, badge_w / 2 + P(1)), label, font=font, fill=color, anchor="mm")
        card.paste(badge, (int(start_x), int(y - badge_w / 2)), badge)
        start_x += badge_w + spacing
    return card, None


def build_answer_scene(row, base):
    cfg_b = CONFIG["branding"]
    static = base.copy()
    d = ImageDraw.Draw(static)
    d.text((W / 2, P(87)), cfg_b["answer_label"], font=get_font("bebas", 400, P(28)), fill=COL["navy"], anchor="mm")
    anims = []
    logo = build_logo_layer(CONFIG["video"]["durations"][0])   # carries on from the question scene
    if logo:
        anims.append(logo)

    # green answer card
    letter, text = correct_choice(row)
    card_w = P(312)
    answer_top, why_top = P(120), P(224)
    answer_text_x = P(56) if letter else P(20)
    answer_text_w = P(312) - answer_text_x - P(20)
    max_card_h = why_top - answer_top - P(12)
    answer_layout = None
    for size in range(38, 11, -1):
        font = get_font("fredoka", 700, P(size))
        lines = wrap_plain(text, font, answer_text_w)
        line_h = P(size * 1.1)
        card_h = max(P(72), len(lines) * line_h + P(18))
        if card_h <= max_card_h:
            answer_layout = (font, lines, line_h, card_h)
            break
    if answer_layout is None:
        answer_layout = (font, lines, line_h, card_h)
    font, lines, line_h, card_h = answer_layout
    card = rounded_sprite(card_w, card_h, P(18), COL["green"])
    cd = ImageDraw.Draw(card)
    if letter:
        cd.text((P(20), card_h / 2), letter, font=get_font("fredoka", 700, P(28)), fill=COL["white"], anchor="lm")
    first_line_y = card_h / 2 - (len(lines) - 1) * line_h / 2
    for line_index, line in enumerate(lines):
        cd.text((answer_text_x, first_line_y + line_index * line_h), line, font=font,
                fill=COL["white"], anchor="lm")
    anims.append(Anim(card, P(24), answer_top, delay=0.0))

    anims.append(Anim(build_why_card(row["explanation"], row.get("example", "")), P(24), why_top, delay=0.6))
    card, icons = build_social_follow_block(cfg_b, origin=(P(24), P(510)), delay=QUIZ_FOLLOW_DELAY)
    anims.append(Anim(card, P(24), P(510), delay=QUIZ_FOLLOW_DELAY))
    if icons:
        anims.append(icons)
    return Scene(static, anims, CONFIG["video"]["durations"][1])


# ---------------------------------------------------------------- audio

SAMPLE_RATE = 44100


def add_tone(buf, start, freq, length, volume, decay=9.0):
    n = int(length * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    envelope = np.exp(-decay * t) * np.minimum(1.0, t / 0.004)
    wave_data = np.sin(2 * math.pi * freq * t) * envelope * volume
    i = int(start * SAMPLE_RATE)
    if i >= len(buf):
        return
    end = min(len(buf), i + n)
    buf[i:end] += wave_data[: end - i]


def add_riser(buf, start, length, f0, f1, volume):
    """A sine that glides from f0 to f1 Hz and gets louder, like a rising tension sound."""
    n = int(length * SAMPLE_RATE)
    t = np.linspace(0, 1, n)
    freq = f0 + (f1 - f0) * t ** 2
    phase = 2 * math.pi * np.cumsum(freq) / SAMPLE_RATE
    envelope = t ** 1.5 * np.minimum(1.0, (1 - t) / 0.05)
    i = int(start * SAMPLE_RATE)
    end = min(len(buf), i + n)
    buf[i:end] += (np.sin(phase) * envelope * volume)[: end - i]


def add_whoosh(buf, start, length, volume):
    """Deprecated: kept only for compatibility, but disabled by default."""
    return


def add_transition_voice(buf, start, volume):
    """A soft ta-na style vocal-ish tone used instead of the harsh whoosh."""
    length = 0.24
    n = int(length * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    base = 220 + 180 * np.sin(np.pi * (t / length))
    tone = np.sin(2 * math.pi * base * t)
    tone += 0.45 * np.sin(2 * math.pi * (base * 1.5) * t)
    envelope = np.sin(np.pi * np.minimum(t / 0.16, 1.0)) ** 1.5
    voice = tone * envelope * volume * 0.9
    i = int(start * SAMPLE_RATE)
    end = min(len(buf), i + n)
    buf[i:end] += voice[: end - i]


AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".mp4"}


def find_music_files(folder):
    if not folder:
        return []
    if isinstance(folder, (list, tuple, set)):
        files = []
        for item in folder:
            files.extend(find_music_files(item))
        return sorted(set(files))

    folder_path = str(folder)
    if not folder_path:
        return []
    if not os.path.isabs(folder_path):
        folder_path = os.path.abspath(os.path.join(PROJECT_ROOT, folder_path))
    if not os.path.isdir(folder_path):
        return []

    matches = []
    for name in sorted(os.listdir(folder_path)):
        full = os.path.join(folder_path, name)
        if os.path.isfile(full) and os.path.splitext(name.lower())[1] in AUDIO_EXTS:
            matches.append(full)
    return matches


def get_audio_cfg(script_name=None):
    cfg = CONFIG if isinstance(CONFIG, dict) else {}
    script_key = str(script_name or "").lower()
    choices = []
    if script_key and isinstance(cfg.get(script_key), dict):
        choices.append(cfg[script_key].get("audio", {}))
    if isinstance(cfg.get("audio"), dict):
        choices.append(cfg["audio"])
    for item in choices:
        if isinstance(item, dict):
            return item
    return {}


MUSIC_PLAYLIST_INDEX = {}


def choose_music_file(script_name=None):
    cfg = get_audio_cfg(script_name)
    dirs = []
    if isinstance(cfg.get("music_dir"), str) and cfg.get("music_dir"): dirs.append(cfg["music_dir"])
    if isinstance(cfg.get("music_folder"), str) and cfg.get("music_folder"): dirs.append(cfg["music_folder"])
    if script_name:
        dirs.extend([
            f"Audio/{script_name}",
            f"Audio/{script_name.title()}",
            f"Audio/{script_name.replace('_', '').title()}",
        ])
    dirs.extend(["Audio/General", "Audio"])

    seen = set()
    for folder in dirs:
        if not folder or folder in seen:
            continue
        seen.add(folder)
        files = find_music_files(folder)
        if not files:
            continue

        key = (script_name or "default", folder)
        idx = MUSIC_PLAYLIST_INDEX.get(key, 0)
        choice = files[idx % len(files)]
        MUSIC_PLAYLIST_INDEX[key] = (idx + 1) % len(files)
        return choice
    return None


def music_to_wav(music_path):
    music_path = str(music_path)
    ext = os.path.splitext(music_path.lower())[1]
    if ext == ".wav":
        return music_path

    ffmpeg_bin = find_ffmpeg_executable()
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required to load music files in formats other than WAV.")
    tmp = tempfile.NamedTemporaryFile(prefix="bg_music_", suffix=".wav", delete=False)
    tmp.close()
    cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", music_path, "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), tmp.name]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0 or not os.path.exists(tmp.name):
        os.unlink(tmp.name) if os.path.exists(tmp.name) else None
        raise RuntimeError(f"Failed to convert music file: {music_path}")
    return tmp.name


def mix_background_music(buf, total_duration, script_name=None, volume=None):
    if not isinstance(buf, np.ndarray):
        return
    audio_cfg = get_audio_cfg(script_name)
    if not audio_cfg.get("enabled", True):
        return
    if not audio_cfg.get("music_enabled", True):
        return
    target_vol = float(volume if volume is not None else audio_cfg.get("music_volume", 0.18))
    if target_vol <= 0:
        return

    music_path = choose_music_file(script_name)
    if not music_path:
        return

    converted = music_to_wav(music_path)
    try:
        with wave.open(converted, "rb") as handle:
            nframes = handle.getnframes()
            sample_rate = handle.getframerate()
            channels = handle.getnchannels()
            frames = handle.readframes(nframes)
        if not frames:
            return
        samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
        if channels > 1:
            samples = samples.reshape(-1, channels)
            samples = samples.mean(axis=1)
        track_total = len(samples) / float(sample_rate)
        if track_total <= 0:
            return

        fade_in = float(audio_cfg.get("music_fade_in", 1.2))
        fade_out = float(audio_cfg.get("music_fade_out", 1.5))
        max_samples = int(round(total_duration * SAMPLE_RATE))
        for i in range(max_samples):
            t = i / SAMPLE_RATE
            if t > total_duration:
                break
            pos = (t % max(track_total, 1e-6)) * sample_rate
            idx = int(min(len(samples) - 1, max(0, pos)))
            fade = min(1.0, t / max(fade_in, 1e-6)) * min(1.0, max(0.0, (total_duration - t)) / max(fade_out, 1e-6))
            buf[i] += samples[idx] * target_vol * max(0.0, fade)
    finally:
        if converted and converted != music_path and os.path.exists(converted):
            os.unlink(converted)


# ---------------------------------------------------------------- voice lines (your own recordings)
#
# Each script can play short voice recordings you put in a folder (for example "Don't say this!").
# They are listed in config.json -> <script> -> "voice" -> "clips". A clip is placed with
#     "scene": "question" | "answer"     which part of the video it belongs to
#     "at": seconds                      start time inside that scene (negative = seconds before its end)
#     "end_at": seconds                  OR the time the clip should END (so it finishes as something appears)
# A missing file is simply skipped. While a voice line plays the music dips and the beeps get quieter.

VOICE_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")
_VOICE_CACHE = {}

QUIZ_VOICE_DEFAULTS = {
    "enabled": True,
    "folder": "Audio/Voice/Quiz",
    "gain": 1.0,
    "effects_scale": 0.5,            # beeps/ticks are scaled by this while the voice is on (0 = no beeps)
    "music_duck": 0.45,              # background music drops to this level under a voice line (1 = off)
    "clips": [
        {"file": "choose_answer", "scene": "question", "at": 0.15},      # "Choose the correct answer!"
        {"file": "answer_is", "scene": "answer", "end_at": 0.35},        # "And the answer is..." (ends as the answer appears)
        {"file": "why", "scene": "answer", "at": 1.0},                    # "Why?" (optional)
        {"file": "outro", "scene": "answer", "at": -3.0},                 # "Follow for a new question every day!" (optional)
    ],
}

QUIZ_TTS_DEFAULTS = {
    "enabled": True,
    "read_question": True,
    "read_options": True,
    "read_correct": True,
    "read_explanation": True,
    "read_example": False,
    "gap": 0.0,
    "rate": "+15%",
    "phrases": {
        "choose_answer": "Choose the correct answer!",
        "answer_is": "And the answer is...",
        "why": "Why?",
        "outro": "Follow for a new question every day!",
    },
}
NO_TTS = False
QUIZ_VOICE_PLAN = None
QUIZ_FOLLOW_DELAY = 1.2


def voice_settings(script_key, defaults):
    """config.json -> script_key -> "voice" merged over the defaults."""
    merged = copy.deepcopy(defaults)
    block = CONFIG.get(script_key) if isinstance(CONFIG, dict) else None
    if isinstance(block, dict) and isinstance(block.get("voice"), dict):
        deep_merge(merged, copy.deepcopy(block["voice"]))
    return merged


def find_voice_file(folder, name):
    """Full path of a voice file (name with or without extension), or None."""
    if not name:
        return None
    name = str(name)
    if os.path.isabs(name) and os.path.isfile(name):
        return name
    options = [name] if os.path.splitext(name)[1].lower() in VOICE_EXTS else [name + ext for ext in VOICE_EXTS]
    for option in options:
        path = os.path.join(folder, option)
        if os.path.isfile(path):
            return path
    return None


def decode_voice_file(path):
    """Mono samples at SAMPLE_RATE from any audio file (through ffmpeg), or None."""
    if path in _VOICE_CACHE:
        return _VOICE_CACHE[path]
    data = None
    ffmpeg_bin = find_ffmpeg_executable()
    if not ffmpeg_bin:
        note_once("Note: ffmpeg was not found, so voice files cannot be used.")
    else:
        cmd = [ffmpeg_bin, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"]
        try:
            raw = subprocess.run(cmd, capture_output=True, check=True).stdout
            data = np.frombuffer(raw, dtype="<f4").astype(np.float64)
            if len(data) < 100:
                data = None
        except (subprocess.CalledProcessError, OSError) as err:
            note_once(f"Note: could not read voice file {os.path.basename(path)}: {err}")
    _VOICE_CACHE[path] = data
    return data


def load_voice_clip(folder, name):
    """(samples, seconds) for one voice file, or None when it is missing or unreadable."""
    if not name:
        return None
    path = find_voice_file(folder, name)
    if path is None:
        note_once(f"Note: voice file '{name}' was not found in {folder} - that voice line is skipped.")
        return None
    data = decode_voice_file(path)
    return (data, len(data) / SAMPLE_RATE) if data is not None else None


def plan_voice(settings, q_len, a_len):
    """Work out when every listed clip plays. Returns {"on", "clips": [(start, samples)], "scale", "duck"}."""
    plan = {"on": False, "clips": [], "scale": 1.0, "duck": float(settings.get("music_duck", 0.45))}
    if not settings.get("enabled", True):
        return plan
    folder = str(settings.get("folder", ""))
    folder = folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))
    gain = float(settings.get("gain", 1.0))
    for item in settings.get("clips", []):
        if not isinstance(item, dict):
            continue
        clip = load_voice_clip(folder, item.get("file"))
        if clip is None:
            continue
        data, seconds = clip
        answer = str(item.get("scene", "question")).lower() == "answer"
        base, length = (q_len, a_len) if answer else (0.0, q_len)
        if "end_at" in item:
            end_at = float(item["end_at"])
            start = base + (length + end_at if end_at < 0 else end_at) - seconds
        else:
            at = float(item.get("at", 0.0))
            start = base + (length + at if at < 0 else at)
        plan["clips"].append((max(0.0, start), data * gain))
    plan["on"] = bool(plan["clips"])
    if plan["on"]:
        plan["scale"] = float(settings.get("effects_scale", 0.5))
    return plan


def _quiz_clip(settings, name):
    folder = str(settings.get("folder", ""))
    folder = folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))
    item = next((clip for clip in settings.get("clips", [])
                 if isinstance(clip, dict)
                 and clip.get("_tts_phrase_key", clip.get("file")) == name), None)
    if not item:
        return None
    return trim_quiz_audio(load_voice_clip(folder, item.get("file")))


def trim_quiz_audio(audio):
    if audio is None:
        return None
    samples, _ = audio
    window = max(1, int(SAMPLE_RATE * 0.01))
    blocks = len(samples) // window
    if blocks == 0:
        return audio
    peak = float(np.max(np.abs(samples)))
    if peak == 0:
        return audio
    block_samples = samples[:blocks * window].reshape(blocks, window)
    rms = np.sqrt(np.mean(block_samples ** 2, axis=1))
    active = np.flatnonzero(rms > max(0.001, peak * 0.01))
    if not len(active):
        return audio
    padding = int(SAMPLE_RATE * 0.04)
    start = max(0, int(active[0]) * window - padding)
    end = min(len(samples), (int(active[-1]) + 1) * window + padding)
    trimmed = samples[start:end]
    return trimmed, len(trimmed) / SAMPLE_RATE


def _quiz_audio(path, settings):
    if not path:
        return None
    if os.path.isabs(str(path)) or os.path.isfile(path):
        data = decode_voice_file(path)
        audio = (data, len(data) / SAMPLE_RATE) if data is not None else None
        return trim_quiz_audio(audio)
    folder = str(settings.get("folder", ""))
    folder = folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))
    return trim_quiz_audio(load_voice_clip(folder, path))


def prepare_quiz_voice(row):
    """Build ordered narration and extend both scenes to fit its generated speech."""
    global QUIZ_VOICE_PLAN, QUIZ_FOLLOW_DELAY
    settings = row.get("_voice_settings") or voice_settings("english", QUIZ_VOICE_DEFAULTS)
    q_len, a_len = CONFIG["video"]["durations"]
    parts = row.get("_tts_audio") or {}
    if not settings.get("enabled", True):
        QUIZ_VOICE_PLAN = None
        QUIZ_FOLLOW_DELAY = 1.2
        return

    gain = float(settings.get("gain", 1.0))
    gap = float(CONFIG["english"].get("tts", {}).get("gap", 0.0))
    clips = []
    t = 0.2
    outro_start = None
    choose = _quiz_clip(settings, "choose_answer")
    if choose:
        clips.append((t, choose[0] * gain))
        t += choose[1] + gap
    question_parts = [parts.get("question")] + list(parts.get("options", []))
    for path in question_parts:
        if not path:
            continue
        audio = _quiz_audio(path, settings)
        if audio:
            data, seconds = audio
            clips.append((t, data * gain))
            t += seconds + gap
    digits = len(CONFIG["countdown"]["digits"])
    CONFIG["countdown"]["start_at"] = max(float(CONFIG["countdown"]["start_at"]), t + 0.3)
    q_len = max(q_len, CONFIG["countdown"]["start_at"] + digits + 0.1)

    t = q_len
    answer_is = _quiz_clip(settings, "answer_is")
    if answer_is:
        clips.append((t, answer_is[0] * gain))
        t += answer_is[1] + gap
    path = parts.get("correct")
    if path:
        audio = _quiz_audio(path, settings)
        if audio:
            data, seconds = audio
            clips.append((t, data * gain))
            t += seconds + gap
    why = _quiz_clip(settings, "why")
    if why:
        clips.append((t, why[0] * gain))
        t += why[1] + gap
    for key in ("explanation", "example"):
        path = parts.get(key)
        if path:
            audio = _quiz_audio(path, settings)
            if audio:
                data, seconds = audio
                clips.append((t, data * gain))
                t += seconds + gap
    outro = _quiz_clip(settings, "outro")
    if outro:
        t += gap
        outro_start = t
        clips.append((t, outro[0] * gain))
        t += outro[1]
    a_len = max(a_len, t - q_len + 0.5)
    CONFIG["video"]["durations"] = [round(q_len, 2), round(a_len, 2)]

    managed = {"choose_answer", "answer_is", "why", "outro"}
    extra_settings = dict(settings, clips=[item for item in settings.get("clips", [])
                                           if not isinstance(item, dict)
                                           or item.get("_tts_phrase_key", item.get("file")) not in managed])
    extra = plan_voice(extra_settings, q_len, a_len)
    clips.extend(extra["clips"])
    plan = {"on": True, "clips": clips, "scale": float(settings.get("effects_scale", 0.5)),
            "duck": float(settings.get("music_duck", 0.45))}
    QUIZ_VOICE_PLAN = plan if clips else None
    if outro_start is not None:
        QUIZ_FOLLOW_DELAY = max(0.0, outro_start - q_len)
    elif clips:
        last_audio_end = max(start + len(samples) / SAMPLE_RATE for start, samples in clips)
        QUIZ_FOLLOW_DELAY = max(0.0, last_audio_end - q_len)
    else:
        QUIZ_FOLLOW_DELAY = 1.2


def attach_quiz_tts(row):
    if NO_TTS or tts_helper is None or not CONFIG.get("english", {}).get("voice", {}).get("enabled", True):
        return
    opts = tts_helper.for_video(tts_helper.settings(CONFIG, "english"))
    if not opts.get("enabled", True):
        return
    voice = voice_settings("english", QUIZ_VOICE_DEFAULTS)
    phrases = {}
    for clip in voice.get("clips", []):
        if not isinstance(clip, dict) or not clip.get("file"):
            continue
        key = os.path.splitext(os.path.basename(str(clip["file"])))[0]
        phrases[key] = opts.get("phrases", {}).get(key, key)
    row["_voice_settings"] = tts_helper.apply_phrase_audio(
        voice, tts_helper.synthesize_phrases(opts, phrases)
    )
    parts = {}
    if row.get("question_audio"):
        parts["question"] = row["question_audio"]
    elif opts.get("read_question") and row.get("question"):
        question = re.sub(r"_{2,}|\[\s*blank\s*\]", " blank ", row["question"], flags=re.IGNORECASE)
        parts["question"] = tts_helper.speak(question, opts)
    if opts.get("read_options"):
        paths = []
        for letter, key in zip(("A", "B", "C"), ("option_a", "option_b", "option_c")):
            existing = row.get(key + "_audio")
            text = clean_option_text(row.get(key, ""))
            spoken_option = f"{letter}. {text}" if text else ""
            paths.append(existing or (tts_helper.speak(spoken_option, opts) if spoken_option else None))
        parts["options"] = paths
    choice = correct_choice(row)[1]
    if row.get("correct_audio"):
        parts["correct"] = row["correct_audio"]
    elif opts.get("read_correct") and choice:
        parts["correct"] = tts_helper.speak(choice, opts)
    for key, flag in (("explanation", "read_explanation"), ("example", "read_example")):
        audio_key = key + "_audio"
        if row.get(audio_key):
            parts[key] = row[audio_key]
        elif opts.get(flag) and row.get(key):
            parts[key] = tts_helper.speak(row[key], opts)
    row["_tts_audio"] = parts


def add_voice(buf, plan):
    for start, samples in plan["clips"]:
        i = int(start * SAMPLE_RATE)
        if i >= len(buf):
            continue
        end = min(len(buf), i + len(samples))
        buf[i:end] += samples[: end - i]


def mix_music_ducked(buf, total_duration, script_name=None, plan=None):
    """mix_background_music, but the music dips while a voice line is playing."""
    duck = float(plan.get("duck", 1.0)) if plan else 1.0
    if not plan or not plan.get("on") or duck >= 1.0:
        mix_background_music(buf, total_duration, script_name=script_name)
        return
    layer = np.zeros_like(buf)
    mix_background_music(layer, total_duration, script_name=script_name)
    envelope = np.ones(len(buf))
    for start, samples in plan["clips"]:
        a = max(0, int((start - 0.1) * SAMPLE_RATE))
        b = min(len(buf), int(start * SAMPLE_RATE + len(samples) + 0.2 * SAMPLE_RATE))
        envelope[a:b] = duck
    k = int(0.12 * SAMPLE_RATE)                          # smooth edges so the music glides down and up
    envelope = np.convolve(envelope, np.ones(k) / k, mode="same")
    buf += layer * envelope


def build_audio(path):
    audio_cfg = CONFIG["audio"]
    q_len, a_len = CONFIG["video"]["durations"]
    buf = np.zeros(int((q_len + a_len + 0.5) * SAMPLE_RATE))
    vol = audio_cfg["volume"]
    voice = QUIZ_VOICE_PLAN or plan_voice(voice_settings("english", QUIZ_VOICE_DEFAULTS), q_len, a_len)
    if voice["on"]:
        vol = vol * voice["scale"]                       # the voice leads, beeps sit quietly underneath

    for i in range(3):                                   # options sliding in
        add_tone(buf, 0.2 + 0.3 * i, 520, 0.08, vol * 0.25, decay=40)

    start = CONFIG["countdown"]["start_at"]
    digits = len(CONFIG["countdown"]["digits"])
    if audio_cfg.get("riser", True):
        add_riser(buf, start, digits, 220, 880, vol * 0.18)
    if audio_cfg.get("clock_ticks", True):               # tick-tock every half second
        for k in range(digits * 2):
            hz = 1900 if k % 2 == 0 else 1500
            add_tone(buf, start + 0.5 * k + 0.25, hz, 0.05, vol * 0.3, decay=120)
    for i, hz in enumerate(audio_cfg["tick_hz"][:digits]):
        add_tone(buf, start + i, hz, 0.18, vol * 0.7, decay=14)
    if audio_cfg.get("transition_voice", True):
        add_transition_voice(buf, max(start + digits, q_len - 0.5), vol * 0.5)
    if not voice["on"]:                                  # the voice replaces the answer ding
        add_tone(buf, q_len + 0.1, 1046.5, 0.5, vol * 0.6, decay=6)
        add_tone(buf, q_len + 0.2, 1568.0, 0.6, vol * 0.5, decay=6)
    add_tone(buf, q_len + 0.6, 520, 0.08, vol * 0.25, decay=40)      # why card
    mix_music_ducked(buf, q_len + a_len, script_name="quiz", plan=voice)
    add_voice(buf, voice)

    peak = float(np.max(np.abs(buf)))
    if peak > 0.95:                                      # keep the mix from clipping
        buf = buf * (0.95 / peak)
    pcm = (np.clip(buf, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm.tobytes())


# ---------------------------------------------------------------- CSV loading


class SheetError(Exception):
    pass


def sheet_csv_url(url):
    return normalize_google_sheet_csv_url(url)


def download_sheet(url, cache_path):
    csv_url = normalize_google_sheet_csv_url(url)
    request = urllib.request.Request(csv_url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as err:
        if err.code in (401, 403, 404):
            raise SheetError(
                f"Google answered {err.code}. Check the link and set sharing to 'Anyone with the link: Viewer'."
            )
        raise SheetError(f"Google answered {err.code}.")
    except (urllib.error.URLError, OSError) as err:
        raise SheetError(f"Could not reach the sheet ({getattr(err, 'reason', err)}).")
    text = raw.decode("utf-8-sig", errors="replace")
    head = text[:600].lower()
    if "<html" in head or "<!doctype html" in head:
        raise SheetError("Google returned a web page instead of data. Set sharing to 'Anyone with the link: Viewer'.")
    os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
    with open(cache_path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return text


def read_csv_rows(source, fallback_path=None):
    """Read rows from a local CSV or a public Google Sheet CSV export URL."""
    candidate = source or fallback_path
    if not candidate:
        raise SystemExit("No CSV input was provided.")

    if str(candidate).lower().startswith(("http://", "https://")):
        cache_path = fallback_path or os.path.join(PROJECT_ROOT, "Testing", "quiz_sheet_cache.csv")
        try:
            text = download_sheet(candidate, cache_path)
        except SheetError as err:
            print(f"Sheet problem: {err}")
            if os.path.exists(cache_path):
                print(f"Using the last downloaded copy ({os.path.relpath(cache_path, PROJECT_ROOT)}) instead.")
                with open(cache_path, "r", encoding="utf-8-sig", newline="") as handle:
                    text = handle.read()
            else:
                raise SystemExit(str(err))
    else:
        path = candidate
        if not os.path.isabs(path):
            path = os.path.abspath(os.path.join(PROJECT_ROOT, path))
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            text = handle.read()

    rows = []
    reader = csv.DictReader(io.StringIO(text))
    for row_number, raw in enumerate(reader, start=2):
        if raw is None:
            continue
        normalised = {}
        for key, value in raw.items():
            if key is None:
                continue
            name = re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")
            normalised[name] = (value or "").strip()
        if not any(str(v or "").strip() for v in normalised.values()):
            continue
        clean = {
            "question": normalised.get("question", ""),
            "option_a": normalised.get("option_a", normalised.get("option_1", "")),
            "option_b": normalised.get("option_b", normalised.get("option_2", "")),
            "option_c": normalised.get("option_c", normalised.get("option_3", "")),
            "correct_option": normalised.get("correct_option", normalised.get("answer", "")),
            "explanation": normalised.get("explanation", ""),
            "example": normalised.get("example", ""),
            "question_audio": normalised.get("question_audio", normalised.get("question_voice", "")),
            "option_a_audio": normalised.get("option_a_audio", normalised.get("option_a_voice", "")),
            "option_b_audio": normalised.get("option_b_audio", normalised.get("option_b_voice", "")),
            "option_c_audio": normalised.get("option_c_audio", normalised.get("option_c_voice", "")),
            "correct_audio": normalised.get("correct_audio", normalised.get("correct_voice", "")),
            "explanation_audio": normalised.get("explanation_audio", normalised.get("explanation_voice", "")),
            "example_audio": normalised.get("example_audio", normalised.get("example_voice", "")),
            "_line": row_number,
        }
        rows.append(clean)
    return rows


# ---------------------------------------------------------------- output

REQUIRED = ["question", "option_a", "option_b", "option_c", "correct_option", "explanation"]


def check_row(row, number):
    missing = [key for key in REQUIRED if not str(row.get(key, "")).strip()]
    if missing:
        raise SystemExit(f"Row {number}: missing value for {', '.join(missing)}")


def build_scenes(row, base):
    return [build_question_scene(row, base), build_answer_scene(row, base)]


def scene_at(scenes, t):
    elapsed = 0.0
    for scene in scenes:
        if t < elapsed + scene.duration:
            return scene, t - elapsed
        elapsed += scene.duration
    return scenes[-1], scenes[-1].duration


def make_video(row, output_path, base, scenes_fn=None, audio_fn=None):
    scenes = (scenes_fn or build_scenes)(row, base)
    fps = CONFIG["video"]["fps"]
    total = sum(scene.duration for scene in scenes)
    frames = int(round(total * fps))
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        use_audio = CONFIG["audio"]["enabled"]
        wav_path = os.path.join(tmp, "audio.wav")
        if use_audio:
            (audio_fn or build_audio)(wav_path)

        ffmpeg_bin = find_ffmpeg_executable()
        if ffmpeg_bin:
            cmd = [ffmpeg_bin, "-y", "-loglevel", "error",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
            if use_audio:
                cmd += ["-i", wav_path]
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
            cmd += ["-c:a", "aac", "-b:a", "160k", "-shortest"] if use_audio else ["-an"]
            cmd += ["-movflags", "+faststart", output_path]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            try:
                for n in range(frames):
                    scene, local = scene_at(scenes, n / fps)
                    proc.stdin.write(scene.render(local).tobytes())
            finally:
                proc.stdin.close()
                code = proc.wait()
            if code != 0:
                raise RuntimeError("ffmpeg failed while encoding the video.")
            return

        try:
            import cv2
        except ImportError:
            raise SystemExit("ffmpeg was not found and OpenCV is not installed. Install ffmpeg (recommended).")
        print("  ffmpeg not found: writing a silent video with OpenCV instead.")
        writer = cv2.VideoWriter(output_path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
        for n in range(frames):
            scene, local = scene_at(scenes, n / fps)
            writer.write(cv2.cvtColor(np.array(scene.render(local)), cv2.COLOR_RGB2BGR))
        writer.release()


def make_preview(row, index, out_dir, base):
    scenes = build_scenes(row, base)
    os.makedirs(out_dir, exist_ok=True)
    q_time = CONFIG["countdown"]["start_at"] + 0.5
    a_time = 3.0
    q_path = os.path.join(out_dir, f"preview_{index:03d}_question.png")
    a_path = os.path.join(out_dir, f"preview_{index:03d}_answer.png")
    scenes[0].render(q_time).save(q_path)
    scenes[1].render(a_time).save(a_path)
    return q_path, a_path


# ---------------------------------------------------------------- styles

def build_style_config(config, style):
    """Copy of the config with one style applied on top.

    A style may contain "colors" (merged into the palette), "background" (replaces the
    background settings completely) and "branding" (merged, e.g. a different logo corner).
    """
    cfg = copy.deepcopy(config)
    if "colors" in style:
        deep_merge(cfg["colors"], style["colors"])
    if "background" in style:
        cfg["background"] = copy.deepcopy(style["background"])
    if "branding" in style:
        deep_merge(cfg["branding"], style["branding"])
    return cfg


def pick_style_index(count, i, mode, last):
    """Index of the style for video number `i` (0-based)."""
    if mode == "random":
        choices = [n for n in range(count) if n != last] or [0]   # never the same style twice in a row
        return random.choice(choices)
    return i % count


def get_styles(config, script_name):
    """(styles, mode) for one script. A script-level list wins, else the shared top-level list.

    Put "styles" and "style_mode" at the top of config.json to share them between the English,
    idiom (and word) generators, or inside "english" / "idiom" to give a script its own looks.
    """
    block = config.get(script_name, {}) if isinstance(config.get(script_name), dict) else {}
    styles = block.get("styles") or config.get("styles") or []
    mode = block.get("style_mode") or config.get("style_mode") or "cycle"
    return styles, mode


def main():
    global NO_TTS
    default_input = os.path.join(PROJECT_ROOT, "Input", "Quiz", "quiz_questions.csv")
    default_output = os.path.join(PROJECT_ROOT, "Output", "Quiz")
    parser = argparse.ArgumentParser(description="Generate short-form English quiz videos.")
    parser.add_argument("--input", default=None, help="CSV file with quiz rows or Google Sheet CSV export URL.")
    parser.add_argument("--output", default=default_output, help="Folder for generated MP4 files.")
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"), help="Optional JSON file that overrides the defaults.")
    parser.add_argument("--fonts", default=None, help="Folder that holds the .ttf files (default: project fonts folder).")
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
    parser.add_argument("--limit", type=int, default=None, help="Only the first N rows.")
    parser.add_argument("--style-start", type=int, default=0, help="Which style the cycle starts on (0 = first).")
    parser.add_argument("--no-tts", action="store_true", help="Do not generate voice with edge-tts.")
    args = parser.parse_args()

    if not os.path.isabs(args.output):
        args.output = os.path.abspath(os.path.join(PROJECT_ROOT, args.output))
    if not os.path.isabs(args.config):
        args.config = os.path.abspath(os.path.join(PROJECT_ROOT, args.config))

    config = apply_script_overrides(load_config(args.config), "english")
    config["english"] = deep_merge({"tts": copy.deepcopy(QUIZ_TTS_DEFAULTS)}, config.get("english", {}))
    configure(config)
    FONT_DIRS.insert(0, args.fonts or os.path.join(PROJECT_ROOT, config["fonts_dir"]))

    source_cfg = config.get("data_source", {})
    default_local = source_cfg.get("path") or default_input
    if not os.path.isabs(default_local):
        default_local = os.path.abspath(os.path.join(PROJECT_ROOT, default_local))

    if args.input is not None:
        input_source = args.input
    elif os.path.exists(default_local):
        input_source = default_local
    elif source_cfg.get("url"):
        input_source = source_cfg.get("url")
    else:
        input_source = default_local

    if not os.path.isabs(input_source) and not input_source.startswith(("http://", "https://")):
        input_source = os.path.abspath(os.path.join(PROJECT_ROOT, input_source))

    rows = read_csv_rows(input_source, fallback_path=default_local)
    if not rows:
        raise SystemExit("The CSV has no question rows.")
    if args.limit is not None:
        rows = rows[: max(0, int(args.limit))]

    styles, mode = get_styles(config, "english")
    base_cache, last = {}, None
    base_durations = list(config["video"]["durations"])
    base_countdown = float(config["countdown"]["start_at"])
    print(f"Styles loaded: {[s.get('name') for s in styles]} (mode: {mode})")
    for i, row in enumerate(rows, 1):
        check_row(row, i)

        if styles:
            idx = pick_style_index(len(styles), i - 1 + args.style_start, mode, last)
            last = idx
            style = styles[idx]
            configure(build_style_config(config, style))   # sets colors/branding for this video
            if idx not in base_cache:
                base_cache[idx] = make_base()               # background is cached per style
            base = base_cache[idx]
            print(f"Row {i}: style '{style.get('name', idx)}'")
        else:
            configure(config)
            base = base_cache.setdefault(None, make_base())

        NO_TTS = args.no_tts
        CONFIG["video"]["durations"] = list(base_durations)
        CONFIG["countdown"]["start_at"] = base_countdown
        attach_quiz_tts(row)
        prepare_quiz_voice(row)

        if args.preview:
            for path in make_preview(row, i, args.output, base):
                print(f"Created: {path}")
        else:
            path = os.path.join(args.output, f"english_quiz_{i:03d}.mp4")
            make_video(row, path, base)
            print(f"Created: {path}")

    if MISSING_FONTS:
        print("\nNote: font files not found for: " + ", ".join(sorted(MISSING_FONTS)) +
              ". A plain system font was used. See the top of this file for the .ttf names.")


if __name__ == "__main__":
    main()