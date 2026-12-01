"""
Wrong vs Correct Shorts Generator
Creates 9:16 (1080x1920) "say it right" videos from every row of a CSV / Google Sheet:
a common mistake first, then the correct sentence and a short reason.
It uses the same look, fonts, styles, branding and audio engine as english_short_generator.py,
so keep both files in the same folder (the same Scripts folder as the idiom and word scripts).

Flow of each video (about 13.5 seconds):
  1. Question  - "SAY IT RIGHT", the WRONG sentence on a card, "Can you fix it?", 3-2-1 counter
  2. Answer    - the wrong sentence struck through, the CORRECT sentence on a green card,
                 a WHY? card with an optional example, follow line

STYLES: the same style list as the other English videos is used (config.json -> "styles" at the top
level, or "wrongright" -> "styles" for looks only for this script):
    "style_mode": "cycle"   style 1, style 2, ... then back to style 1
    "style_mode": "random"  a random style per video (never the same one twice in a row)

CSV / GOOGLE SHEET COLUMNS (first row = headers; use a new tab):
    wrong_sentence     e.g. I am *agree* with you.
    correct_sentence   e.g. I *agree* with you.
    explanation        (optional) e.g. "Agree" is a verb, so we do not use "am" before it.
    example            (optional) e.g. She *agrees* with me.
  Wrap the mistake / the fix in *stars*. On the question the stars are hidden (so the mistake is
  not given away); on the answer the mistake is marked in red and the fix in yellow.
  Header names "wrong" and "correct" also work.

Install:
    python -m pip install pillow numpy
    ffmpeg must be on your PATH (needed for audio and H.264 encoding)

Run:
    python wrong_right_short_generator.py
    python wrong_right_short_generator.py --input wrong_right.csv --output videos_wrong_right
    python wrong_right_short_generator.py --preview            (PNG stills only, very fast)
    python wrong_right_short_generator.py --limit 3
    python wrong_right_short_generator.py --style-start 2      (cycle begins at the 3rd style)
"""
import argparse
import copy
import csv
import io
import os
import random
import re
import subprocess
import sys
import wave

import numpy as np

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

WR_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": os.path.join(PROJECT_ROOT, "Input", "WrongRight", "wrong_right.csv"),
    "cache_file": os.path.join(PROJECT_ROOT, "Testing", "wrong_right_sheet_cache.csv"),
    "durations": [5.5, 8.0],         # [question scene, answer scene] in seconds
    "countdown_start": 2.0,          # seconds into the first scene when "3" appears
    "title": "SAY IT RIGHT",
    "prompt": "Can you fix this sentence?",
    "answer_title": "SAY THIS INSTEAD",
    "wrong_label": "WRONG",
    "correct_label": "CORRECT",
    "why_label": "WHY?",
    "example_prefix": "e.g. ",
    "follow_text": "Follow for a new tip every day",
    "wrong_color": [214, 45, 60],    # red used for the WRONG tag, outline and the struck-through mistake
    "voice": {
        "enabled": True,                         # false = no voice at all (the old beeps-only video)
        "folder": "Audio/Voice/WrongRight",      # put your voice files here (mp3, wav, m4a, ogg, flac, aac)
        "files": {                               # file name (with or without extension) for each fixed phrase
            "dont_say_this": "dont_say_this",        # "Don't say this!"  plays when the WRONG card appears
            "can_you_fix_it": "can_you_fix_it",      # "Can you fix it?"  plays before the countdown (optional)
            "instead_say_this": "instead_say_this",  # "Instead, say this!" plays when the answer starts
            "why": "why",                            # "Why?" plays before the WHY? card (optional)
        },
        "gain": 1.0,             # loudness of the voice files (1.0 = as recorded)
        "gap": 0.15,             # seconds of silence between two voice clips
        "effects_scale": 0.5,    # beeps/ticks are scaled by this while a voice is playing (0 = no beeps)
        "music_duck": 0.45,      # background music drops to this level while the voice speaks (1 = no ducking)
    },
    "tts": {
        "read_wrong": True,
        "read_correct": True,
        "read_explanation": True,
        "read_example": False,
        "phrases": {
            "dont_say_this": "Don't say this!",
            "can_you_fix_it": "Can you fix it?",
            "instead_say_this": "Instead, say this!",
            "why": "Why?",
        },
    },
}

VOICE_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")

ALIASES = {
    "wrong_audio": ("wrong_audio", "wrong_voice"),          # optional: file that reads the wrong sentence aloud
    "correct_audio": ("correct_audio", "correct_voice"),    # optional: file that reads the correct sentence aloud
    "explanation_audio": ("explanation_audio", "explanation_voice"),
    "example_audio": ("example_audio", "example_voice"),
    "wrong_sentence": ("wrong_sentence", "wrong", "incorrect", "incorrect_sentence", "mistake"),
    "correct_sentence": ("correct_sentence", "correct", "right", "right_sentence"),
    "explanation": ("explanation", "why", "reason"),
    "example": ("example", "examples"),
}
REQUIRED = ["wrong_sentence", "correct_sentence"]


def cfg():
    return eg.CONFIG["wrongright"]


def red():
    return tuple(int(v) for v in cfg()["wrong_color"])


def mix(a, b, t):
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


# ---------------------------------------------------------------- voice files and timing

_AUDIO_CACHE = {}
PLAN = {"clips": [], "green_delay": 0.4, "why_delay": 1.0, "follow_delay": 2.0}


def voice_folder(v):
    folder = v.get("folder", "Audio/Voice/WrongRight")
    return folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))


def find_voice_file(folder, name):
    """Full path of a voice file given its name with or without extension, else None."""
    if not name:
        return None
    if os.path.isabs(str(name)) and os.path.isfile(name):
        return name
    candidates = [name] if os.path.splitext(name)[1].lower() in VOICE_EXTS else [name + e for e in VOICE_EXTS]
    for c in candidates:
        path = os.path.join(folder, c)
        if os.path.isfile(path):
            return path
    return None


def decode_audio(path):
    """Mono float samples at the engine sample rate (any format, through ffmpeg). None if unreadable."""
    if path in _AUDIO_CACHE:
        return _AUDIO_CACHE[path]
    data = None
    ffmpeg = eg.find_ffmpeg_executable()
    if ffmpeg:
        cmd = [ffmpeg, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(eg.SAMPLE_RATE), "-f", "f32le", "-"]
        try:
            raw = subprocess.run(cmd, capture_output=True, check=True).stdout
            data = np.frombuffer(raw, dtype="<f4").astype(np.float64)
            if len(data) < 100:
                data = None
        except (subprocess.CalledProcessError, OSError) as exc:
            print(f"Note: could not read voice file {os.path.basename(path)}: {exc}")
    else:
        print("Note: ffmpeg was not found, so voice files cannot be used.")
    _AUDIO_CACHE[path] = data
    return data


def pick_music(audio):
    """One random track from audio.music_dir (relative to the project folder), or None."""
    folder = audio.get("music_dir")
    if not folder:
        return None
    full = folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))
    if not os.path.isdir(full):
        eg.note_once(f"Note: music folder not found: {full} - no background music.")
        return None
    files = sorted(os.path.join(full, f) for f in os.listdir(full) if f.lower().endswith(VOICE_EXTS))
    if not files:
        eg.note_once(f"Note: no music files in {full} - no background music.")
        return None
    return random.choice(files)


def add_music(buf, audio, voice_cfg):
    """Background music from audio.music_dir: fades in/out, loops if short, ducks under the voice."""
    path = pick_music(audio)
    if not path:
        return
    data = decode_audio(path)
    if data is None:
        return
    sr, n = eg.SAMPLE_RATE, len(buf)
    peak = float(np.max(np.abs(data))) or 1.0
    track = data / peak
    if len(track) < n:                                    # short track: loop it
        track = np.resize(track, n)
    track = track[:n].copy()
    fade_in = int(float(audio.get("music_fade_in", 1.0)) * sr)
    fade_out = int(float(audio.get("music_fade_out", 1.4)) * sr)
    if fade_in > 0:
        m = min(fade_in, n)
        track[:m] *= np.linspace(0, 1, m)
    if fade_out > 0:
        m = min(fade_out, n)
        track[-m:] *= np.linspace(1, 0, m)
    duck = float(voice_cfg.get("music_duck", 0.45))
    if PLAN.get("voiced") and duck < 1.0:                 # music dips while a voice line plays
        env = np.ones(n)
        for t0, samples in PLAN["clips"]:
            a = max(0, int((t0 - 0.1) * sr))
            b = min(n, int(t0 * sr + len(samples) + 0.2 * sr))
            env[a:b] = duck
        k = int(0.12 * sr)
        env = np.convolve(env, np.ones(k) / k, mode="same")
        track *= env
    buf += track * float(audio.get("music_volume", 0.8)) * float(audio.get("volume", 0.5))
    print("   music: " + os.path.basename(path))


def plan_row(row, conf):
    """Work out when each voice clip plays and shift the visuals to match. Writes the new timings into
    `conf` (durations, countdown_start) and into PLAN (delays + the list of clips to mix)."""
    v = conf.get("voice") or {}
    plan = {"clips": [], "green_delay": 0.4, "why_delay": 1.0, "follow_delay": 2.0}
    if v.get("enabled", True):
        folder = voice_folder(v)
        gap = float(v.get("gap", 0.1))
        gain = float(v.get("gain", 1.0))
        files = v.get("files", {})
        digits = len(eg.CONFIG["countdown"]["digits"])
        q_len, a_len = conf["durations"]
        start = conf["countdown_start"]

        def load(name):
            """(samples, seconds) for a fixed phrase or a per-row file name, or None."""
            if not name:
                return None
            path = find_voice_file(folder, name)
            if path is None:
                eg.note_once(f"Note: voice file '{name}' was not found in {folder} - that voice line is skipped.")
                return None
            data = decode_audio(path)
            return (data, len(data) / eg.SAMPLE_RATE) if data is not None else None

        def add(t, item):
            plan["clips"].append((t, item[0] * gain))

        # --- question scene
        t = 0.2
        for source in (load(files.get("dont_say_this", "dont_say_this")), load(row.get("wrong_audio"))):
            if source:
                add(t, source)
                t += source[1] + gap
        fix = load(files.get("can_you_fix_it", "can_you_fix_it"))
        if fix:
            add(t, fix)
            t += fix[1]
        if plan["clips"]:
            start = max(start, t + 0.3)
        q_len = max(q_len, start + digits + 0.5)

        # --- answer scene (times below are inside the answer scene; stored clips use absolute time)
        t = 0.1
        green = 0.4
        instead = load(files.get("instead_say_this", "instead_say_this"))
        if instead:
            plan["clips"].append((q_len + t, instead[0] * gain))
            green = max(0.4, t + instead[1] * 0.75)
            t += instead[1] + gap
        end = green + 0.6
        spoken = load(row.get("correct_audio"))
        if spoken:
            plan["clips"].append((q_len + max(green + 0.15, t), spoken[0] * gain))
            end = max(green + 0.15, t) + spoken[1]
        why_delay = max(1.0, end - 0.1) if (instead or spoken) else 1.0
        if row.get("explanation"):
            why = load(files.get("why", "why"))
            if why:
                why_delay = max(why_delay, end + gap + 0.05)
                plan["clips"].append((q_len + why_delay - 0.05, why[0] * gain))
                end = why_delay + why[1]
            said = load(row.get("explanation_audio"))
            if said:
                t_said = end + gap if why else why_delay + 0.5
                plan["clips"].append((q_len + t_said, said[0] * gain))
                end = t_said + said[1]
            sample = load(row.get("example_audio"))
            if sample:
                plan["clips"].append((q_len + end + gap, sample[0] * gain))
                end = end + gap + sample[1]
        follow = max(2.0, (why_delay if (instead or spoken) else 0) + 1.2)
        if plan["clips"]:
            follow = max(follow, end + 0.4)
        a_len = max(a_len, follow + 3.5)
        plan.update(green_delay=green, why_delay=why_delay, follow_delay=follow)
        conf["durations"] = [round(q_len, 2), round(a_len, 2)]
        conf["countdown_start"] = round(start, 2)
        plan["voiced"] = bool(plan["clips"])
    PLAN.clear()
    PLAN.update(plan)


# ---------------------------------------------------------------- drawing helpers

def draw_title(d, text, cy=None):
    """Draw a spaced heading in a compact, high-contrast banner."""
    P = eg.P
    size = 28
    while size > 14:
        font = eg.get_font("bebas", 400, P(size))
        spacing = 0.16 * P(size)
        text_width = sum(font.getlength(ch) for ch in text) + spacing * (len(text) - 1)
        if text_width <= P(300):
            break
        size -= 1
    center_y = cy if cy is not None else P(67)
    padding = P(12)
    half_height = P(19)
    d.rounded_rectangle(
        (eg.W / 2 - text_width / 2 - padding, center_y - half_height,
         eg.W / 2 + text_width / 2 + padding, center_y + half_height),
        radius=P(9), fill=eg.COL["navy"], outline=eg.COL["yellow"], width=P(2),
    )
    eg.spaced_text(d, text, eg.W / 2, center_y, font, spacing, eg.COL["white"])


def icon(d, kind, cx, cy, r, color, width):
    if kind == "x":
        d.line((cx - r, cy - r, cx + r, cy + r), fill=color, width=width)
        d.line((cx - r, cy + r, cx + r, cy - r), fill=color, width=width)
    else:
        d.line((cx - r, cy, cx - r * 0.25, cy + r * 0.8, cx + r, cy - r * 0.7), fill=color, width=width, joint="curve")


def tag(d, x, y, kind, label, fill, color):
    """Small pill with a cross / check mark and a label."""
    P = eg.P
    font = eg.get_font("poppins", 800, P(13))
    h, r = P(24), P(5)
    w = P(12) + 2 * r + P(6) + font.getlength(label) + P(12)
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=fill)
    icon(d, kind, x + P(12) + r, y + h / 2, r, color, max(2, P(2)))
    d.text((x + P(12) + 2 * r + P(6), y + h / 2 + 1), label, font=font, fill=color, anchor="lm")


def left_spaced(d, text, x, cy, font, spacing, fill):
    for ch in text:
        d.text((x, cy), ch, font=font, fill=fill, anchor="lm")
        x += font.getlength(ch) + spacing


def line_width(line):
    return line[-1]["x"] + line[-1]["w"]


def parse(text, plain=False):
    words = eg.parse_marks(text)
    if plain:
        for w in words:
            w["mark"] = False
    return words


def draw_line(d, line, x0, cy, font, font_mark, size, text_color, mark_mode, mark_fill=None, mark_text=None,
              strike=None):
    """One wrapped line. mark_mode: 'box' = coloured box behind marked words (mark_text on top),
    'under' = marked words coloured mark_fill and underlined, None = marked words look normal.
    strike = colour of a line through the whole text."""
    if mark_mode == "box":
        i = 0
        while i < len(line):
            if line[i]["mark"]:
                j = i
                while j + 1 < len(line) and line[j + 1]["mark"]:
                    j += 1
                pad = font.getlength(" ") * 0.45
                d.rounded_rectangle((x0 + line[i]["x"] - pad, cy - size * 0.58,
                                     x0 + line[j]["x"] + line[j]["w"] + pad, cy + size * 0.58),
                                    radius=size * 0.2, fill=mark_fill)
                i = j + 1
            else:
                i += 1
    for word in line:
        f = font_mark if word["mark"] else font
        color = text_color
        if word["mark"] and mark_mode == "box":
            color = mark_text
        elif word["mark"] and mark_mode == "under":
            color = mark_fill
        d.text((x0 + word["x"], cy), word["t"], font=f, fill=color, anchor="lm")
        if word["mark"] and mark_mode == "under":
            th = max(3, int(size * 0.13))
            y = cy + size * 0.42
            d.rectangle((x0 + word["x"], y, x0 + word["x"] + word["w"], y + th), fill=mark_fill)
    if strike is not None:
        d.line((x0 - 3, cy + 1, x0 + line_width(line) + 3, cy + 1), fill=strike, width=max(2, int(size * 0.09)))


def fit(words, sizes, max_w, max_lines, weight=600, bold=700):
    """Largest font size from `sizes` whose wrapped text fits in max_lines (else the smallest)."""
    P = eg.P
    for size in sizes:
        font, fbold = eg.get_font("fredoka", weight, P(size)), eg.get_font("fredoka", bold, P(size))
        lines = eg.wrap_words(words, font, fbold, max_w)
        if len(lines) <= max_lines:
            break
    return size, font, fbold, lines


# ---------------------------------------------------------------- scene 1: the wrong sentence

def build_question_scene(row, base):
    P, COL = eg.P, eg.COL
    conf = cfg()
    static = base.copy()
    d = eg.ImageDraw.Draw(static)
    draw_title(d, conf["title"])
    prompt_font = eg.fit_font("bebas", 400, P(26), conf["prompt"], P(300))
    prompt_width = min(P(324), prompt_font.getlength(conf["prompt"]) + P(24))
    prompt_y = P(112)
    d.rounded_rectangle(
        (eg.W / 2 - prompt_width / 2, prompt_y - P(18),
         eg.W / 2 + prompt_width / 2, prompt_y + P(18)),
        radius=P(12), fill=COL["yellow"], outline=COL["navy"], width=P(2),
    )
    d.text((eg.W / 2, prompt_y), conf["prompt"], font=prompt_font, fill=COL["navy"], anchor="mm")

    words = parse(row["wrong_sentence"], plain=True)                  # the mistake is not marked here
    size, font, fbold, lines = fit(words, range(36, 21, -2), P(312 - 6 - 44), 6)
    line_h = P(size * 1.25)
    head = P(14) + P(24) + P(14)
    card_h = head + len(lines) * line_h + P(22)
    card = eg.rounded_sprite(P(312), card_h, P(22), COL["cream"], red(), P(3))
    cd = eg.ImageDraw.Draw(card)
    tag(cd, P(16), P(14), "x", conf["wrong_label"], red(), (255, 255, 255))
    for i, line in enumerate(lines):
        draw_line(cd, line, P(156) - line_width(line) / 2, head + (i + 0.5) * line_h, font, fbold, P(size),
                  COL["navy"], None)

    top = P(140) + max(0, (P(350) - card_h) // 2)                     # centred between prompt and counter
    anims = [eg.Anim(card, P(24), top, delay=0.2)]
    logo = eg.build_logo_layer(0.0)
    if logo:
        anims.append(logo)

    start = conf["countdown_start"]
    digits = eg.CONFIG["countdown"]["digits"]
    diameter = P(60)
    for i, digit in enumerate(digits):
        sprite = eg.circle_sprite(diameter, COL["navy"])
        eg.ImageDraw.Draw(sprite).text(
            (diameter / 2, diameter / 2 + P(1)), str(digit),
            font=eg.get_font("poppins", 800, P(32)), fill=COL["yellow"], anchor="mm",
        )
        last = i == len(digits) - 1
        anims.append(eg.Anim(sprite, eg.W / 2 - diameter / 2, P(506), delay=start + i,
                             until=None if last else start + i + 1, fade=(i == 0)))
    return eg.Scene(static, anims, conf["durations"][0])


# ---------------------------------------------------------------- scene 2: the correct sentence

def build_answer_scene(row, base):
    P, COL = eg.P, eg.COL
    conf = cfg()
    R = red()
    static = base.copy()
    d = eg.ImageDraw.Draw(static)
    draw_title(d, conf["answer_title"], cy=P(70))

    wrong_words = parse(row["wrong_sentence"])
    right_words = parse(row["correct_sentence"])
    why_words = parse(row.get("explanation", ""))
    example = row.get("example", "").strip()
    ex_words = parse(conf["example_prefix"] + example) if example else []
    dim = mix(COL["navy"], COL["cream"], 0.35)

    # shrink the three blocks together until the stack fits above the follow line
    for step in range(0, 9):
        k = 1.0 - 0.05 * step
        s_size, s_font, s_bold, s_lines = fit(wrong_words, range(round(20 * k), 11, -1), P(312 - 66), 2)
        s_lh = P(s_size * 1.3)
        s_h = P(12) + len(s_lines) * s_lh + P(12)

        r_size, r_font, r_bold, r_lines = fit(right_words, range(round(30 * k), 15, -2), P(312 - 44), 3)
        r_lh = P(r_size * 1.22)
        r_h = P(12) + P(24) + P(8) + len(r_lines) * r_lh + P(16)

        w_h, w_lines, e_lines = 0, [], []
        w_size = round(24 * k)
        e_size = round(21 * k)
        if why_words or ex_words:
            w_font, w_bold = eg.get_font("fredoka", 600, P(w_size)), eg.get_font("fredoka", 700, P(w_size))
            e_font, e_bold = eg.get_font("fredoka", 500, P(e_size)), eg.get_font("fredoka", 700, P(e_size))
            w_lines = eg.wrap_words(why_words, w_font, w_bold, P(312 - 6 - 40)) if why_words else []
            e_lines = eg.wrap_words(ex_words, e_font, e_bold, P(312 - 6 - 40)) if ex_words else []
            w_lh, e_lh = P(w_size * 1.28), P(e_size * 1.32)
            w_h = P(22) + P(22) + P(10) + len(w_lines) * w_lh + P(20)
            if e_lines:
                w_h += P(10) + len(e_lines) * e_lh
        total = s_h + P(8) + r_h + ((P(8) + w_h) if w_h else 0)
        if total <= P(500 - 104):
            break

    anims = []
    y = P(104)

    # struck-through wrong sentence
    strip = eg.rounded_sprite(P(312), s_h, P(16), COL["cream"], R, P(2))
    sd = eg.ImageDraw.Draw(strip)
    icon(sd, "x", P(27), s_h / 2, P(6), R, max(3, P(3)))
    cx = P(50) + (P(312) - P(50) - P(14)) / 2
    for i, line in enumerate(s_lines):
        draw_line(sd, line, cx - line_width(line) / 2, P(12) + (i + 0.5) * s_lh, s_font, s_bold, P(s_size),
                  dim, "under", R, strike=R)
    anims.append(eg.Anim(strip, P(24), y, delay=0.05))
    y += s_h + P(8)

    # green correct sentence
    good = eg.rounded_sprite(P(312), r_h, P(22), COL["green"], COL["navy"], P(3))
    gd = eg.ImageDraw.Draw(good)
    tag(gd, P(16), P(12), "check", conf["correct_label"], COL["white"], COL["green"])
    for i, line in enumerate(r_lines):
        draw_line(gd, line, P(156) - line_width(line) / 2, P(12) + P(24) + P(8) + (i + 0.5) * r_lh, r_font, r_bold,
                  P(r_size), COL["white"], "box", COL["yellow"], COL["navy"])
    anims.append(eg.Anim(good, P(24), y, delay=PLAN["green_delay"]))
    y += r_h + P(8)

    # why + example card
    if w_h:
        why = eg.rounded_sprite(P(312), w_h, P(22), COL["cream"], COL["navy"], P(3))
        wd = eg.ImageDraw.Draw(why)
        label_font = eg.get_font("poppins", 800, P(15))
        left_spaced(wd, conf["why_label"], P(23), P(22) + P(11), label_font, 0.14 * P(15), COL["navy"])
        ty = P(22) + P(22) + P(10)
        for i, line in enumerate(w_lines):
            draw_line(wd, line, P(23), ty + (i + 0.5) * w_lh, w_font, w_bold, P(w_size), COL["navy"],
                      "box", COL["yellow"], COL["navy"])
        ty += len(w_lines) * w_lh
        if e_lines:
            ty += P(10)
            for i, line in enumerate(e_lines):
                draw_line(wd, line, P(23), ty + (i + 0.5) * e_lh, e_font, e_bold, P(e_size), COL["navy"],
                          "under", COL["green"])
        anims.append(eg.Anim(why, P(24), y, delay=PLAN["why_delay"]))

    logo = eg.build_logo_layer(conf["durations"][0])          # keeps moving from the first scene
    if logo:
        anims.append(logo)

    follow, icons = eg.build_social_follow_block(eg.CONFIG.get("branding", {}), origin=(P(24), P(510)), delay=PLAN["follow_delay"])
    anims.append(eg.Anim(follow, P(24), P(510), delay=PLAN["follow_delay"]))
    if icons:
        anims.append(icons)
    return eg.Scene(static, anims, conf["durations"][1])


def build_scenes(row, base):
    return [build_question_scene(row, base), build_answer_scene(row, base)]


# ---------------------------------------------------------------- audio

def build_audio(path):
    conf = cfg()
    audio = eg.CONFIG["audio"]
    q_len, a_len = conf["durations"]
    sr = eg.SAMPLE_RATE
    buf = np.zeros(int((q_len + a_len + 0.5) * sr))
    vol = audio["volume"]
    start = conf["countdown_start"]
    digits = len(eg.CONFIG["countdown"]["digits"])

    voiced = bool(PLAN.get("voiced"))
    if audio.get("music_dir"):
        add_music(buf, audio, conf.get("voice") or {})
    if voiced:                                   # the voice leads: beeps and ticks sit quietly underneath
        vol = vol * float((conf.get("voice") or {}).get("effects_scale", 0.5))
    g, w = PLAN["green_delay"], PLAN["why_delay"]

    eg.add_tone(buf, 0.2, 520, 0.08, vol * 0.25, decay=40)                     # wrong card
    if audio.get("riser", True):
        eg.add_riser(buf, start, digits, 220, 880, vol * 0.18)
    if audio.get("clock_ticks", True):
        for k in range(digits * 2):
            eg.add_tone(buf, start + 0.5 * k + 0.25, 1900 if k % 2 == 0 else 1500, 0.05, vol * 0.3, decay=120)
    for i, hz in enumerate(audio["tick_hz"][:digits]):
        eg.add_tone(buf, start + i, hz, 0.18, vol * 0.7, decay=14)
    if audio.get("whoosh", True):
        eg.add_whoosh(buf, max(start + digits, q_len - 0.5), 0.5, vol * 0.5)

    if not voiced:                                                             # answer ding (the voice replaces it)
        eg.add_tone(buf, q_len + 0.1, 1046.5, 0.5, vol * 0.6, decay=6)
        eg.add_tone(buf, q_len + 0.2, 1568.0, 0.6, vol * 0.5, decay=6)
    eg.add_tone(buf, q_len + g + 0.1, 520, 0.08, vol * 0.25, decay=40)         # correct card
    eg.add_tone(buf, q_len + w + 0.1, 520, 0.08, vol * 0.25, decay=40)         # why card

    for t0, samples in PLAN["clips"]:                                          # voice lines
        i = int(t0 * sr)
        if i < len(buf):
            end = min(len(buf), i + len(samples))
            buf[i:end] += samples[: end - i]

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

def parse_rows(text):
    rows = []
    for number, raw in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        norm = {re.sub(r"[^a-z0-9]+", "_", str(k).strip().lower()).strip("_"): (v or "").strip()
                for k, v in raw.items() if k is not None}
        if not any(norm.values()):
            continue
        row = {"_line": number}
        for key, names in ALIASES.items():
            row[key] = next((norm[n] for n in names if norm.get(n)), "")
        rows.append(row)
    return rows


def check_row(row, number):
    missing = [key for key in REQUIRED if not str(row.get(key, "")).strip()]
    if missing:
        raise SystemExit(f"Row {number}: missing value for {', '.join(missing)}")


def slug(text):
    text = re.sub(r"\*", "", text)
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "tip"


def load_csv_text(args, conf):
    cache = conf["cache_file"] if os.path.isabs(conf["cache_file"]) else os.path.abspath(os.path.join(PROJECT_ROOT, conf["cache_file"]))
    if args.input:
        source = args.input
        if source.lower().startswith(("http://", "https://")):
            try:
                return eg.download_sheet(source, cache), "your Google Sheet"
            except eg.SheetError as err:
                print(f"Sheet problem: {err}")
                if os.path.exists(cache):
                    print(f"Using the last downloaded copy ({os.path.basename(cache)}) instead.")
                    with open(cache, encoding="utf-8-sig", newline="") as handle:
                        return handle.read(), "the saved copy of your sheet"
                raise SystemExit(str(err))
        if not os.path.exists(source):
            raise SystemExit(f"Input file not found: {source}")
        with open(source, encoding="utf-8-sig", newline="") as handle:
            return handle.read(), f"file {source}"

    url = str(conf.get("sheet_url", "")).strip()
    problem = ""
    if url.lower().startswith("http"):
        try:
            return eg.download_sheet(url, cache), "your Google Sheet"
        except eg.SheetError as err:
            problem = str(err)
            print(f"Sheet problem: {problem}")
        if os.path.exists(cache):
            print(f"Using the last downloaded copy ({os.path.basename(cache)}) instead.")
            with open(cache, encoding="utf-8-sig", newline="") as handle:
                return handle.read(), "the saved copy of your sheet"

    fallback = conf["csv_fallback"]
    if not os.path.isabs(fallback):
        fallback = os.path.abspath(os.path.join(PROJECT_ROOT, fallback))
    if os.path.exists(fallback):
        if problem:
            print("Using the local CSV instead.")
        with open(fallback, encoding="utf-8-sig", newline="") as handle:
            return handle.read(), f"file {os.path.relpath(fallback, PROJECT_ROOT)}"
    raise SystemExit(problem or "No data: add \"sheet_url\" under \"wrongright\" in config.json, "
                                "or put your rows in Input/WrongRight/wrong_right.csv, or use --input file.csv")


def attach_tts(row, conf):
    """Generate row speech unless an audio file was explicitly provided."""
    if NO_TTS or tts_helper is None or not conf.get("voice", {}).get("enabled", True):
        return
    opts = tts_helper.for_video(tts_helper.settings(eg.CONFIG, "wrongright"))
    if not opts.get("enabled", True):
        return
    files = conf["voice"].setdefault("files", {})
    phrase_texts = opts.get("phrases", {})
    phrase_audio = tts_helper.synthesize_phrases(opts, phrase_texts)
    for key, path in phrase_audio.items():
        files[key] = path
    for key, field, flag in (
        ("wrong_audio", "wrong_sentence", "read_wrong"),
        ("correct_audio", "correct_sentence", "read_correct"),
        ("explanation_audio", "explanation", "read_explanation"),
        ("example_audio", "example", "read_example"),
    ):
        if row.get(key) or not opts.get(flag) or not row.get(field):
            continue
        path = tts_helper.speak(row[field], opts)
        if path:
            row[key] = path


def main():
    default_output = os.path.join(PROJECT_ROOT, "Output", "WrongRight")
    parser = argparse.ArgumentParser(description="Generate short-form wrong-vs-correct English videos.")
    parser.add_argument("--input", default=None, help="CSV file or Google Sheet CSV link (overrides config).")
    parser.add_argument("--output", default=default_output, help="Folder for generated MP4 files.")
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"), help="JSON file with your settings.")
    parser.add_argument("--fonts", default=None, help="Folder that holds the .ttf files (default: project fonts folder).")
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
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

    config = eg.apply_script_overrides(eg.load_config(args.config), "wrongright")
    config["wrongright"] = eg.deep_merge(copy.deepcopy(WR_DEFAULTS), config.get("wrongright", {}))
    durations = config["wrongright"]["durations"]
    if not (isinstance(durations, list) and len(durations) == 2 and all(x > 0 for x in durations)):
        print("Note: wrongright.durations must be two numbers. Using defaults.")
        config["wrongright"]["durations"] = list(WR_DEFAULTS["durations"])
    config["video"]["durations"] = config["wrongright"]["durations"]     # the encoder reads this
    config["countdown"]["start_at"] = config["wrongright"]["countdown_start"]
    eg.configure(config)
    eg.FONT_DIRS.insert(0, args.fonts or os.path.join(PROJECT_ROOT, config["fonts_dir"]))

    text, source = load_csv_text(args, config["wrongright"])
    rows = parse_rows(text)
    if not rows:
        raise SystemExit("The data has no rows.")
    if args.limit:
        rows = rows[: args.limit]
    print(f"Read {len(rows)} row(s) from {source}.")

    styles, mode = eg.get_styles(config, "wrongright")
    base_cache, last = {}, None
    print(f"Styles loaded: {[s.get('name') for s in styles]} (mode: {mode})")
    os.makedirs(args.output, exist_ok=True)

    for i, row in enumerate(rows, 1):
        check_row(row, i)
        if styles:
            idx = eg.pick_style_index(len(styles), i - 1 + args.style_start, mode, last)
            last = idx
            style = styles[idx]
            eg.configure(eg.build_style_config(config, style))      # colours/branding for this video
            if idx not in base_cache:
                base_cache[idx] = eg.make_base()                     # background cached per style
            base = base_cache[idx]
            print(f"Row {i}: style '{style.get('name', idx)}'")
        else:
            eg.configure(config)
            base = base_cache.setdefault(None, eg.make_base())

        row_conf = copy.deepcopy(eg.CONFIG["wrongright"])
        attach_tts(row, row_conf)
        plan_row(row, row_conf)                                       # voice timing for this row
        eg.CONFIG["wrongright"]["durations"] = list(row_conf["durations"])
        eg.CONFIG["wrongright"]["countdown_start"] = row_conf["countdown_start"]
        eg.CONFIG["video"]["durations"] = list(row_conf["durations"])
        eg.CONFIG["countdown"]["start_at"] = row_conf["countdown_start"]

        if args.preview:
            scenes = build_scenes(row, base)
            a = os.path.join(args.output, f"preview_{i:03d}_wrong.png")
            b = os.path.join(args.output, f"preview_{i:03d}_correct.png")
            scenes[0].render(config["wrongright"]["countdown_start"] + 0.5).save(a)
            scenes[1].render(4.0).save(b)
            print(f"Created: {a}\nCreated: {b}")
        else:
            path = os.path.join(args.output, f"wrong_right_{i:03d}_{slug(row['correct_sentence'])}.mp4")
            eg.make_video(row, path, base, scenes_fn=build_scenes, audio_fn=build_audio)
            print(f"Created: {path}")

    if eg.MISSING_FONTS:
        print("\nNote: font files not found for: " + ", ".join(sorted(eg.MISSING_FONTS)) +
              ". A plain system font was used. See english_short_generator.py for the .ttf names.")


if __name__ == "__main__":
    main()