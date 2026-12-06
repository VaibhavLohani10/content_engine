"""
Idiom Shorts Generator
Creates 9:16 (1080x1920) "idiom meaning" videos from every row of idioms.csv.
It uses the same look, fonts, styles and audio engine as english_short_generator.py,
so keep both files in the same folder.

Flow of each video (about 13.5 seconds):
  1. Idiom        - "IDIOM OF THE DAY", the idiom on a big card, "Can you guess the meaning?", 3-2-1
  2. Meaning      - idiom title, green MEANS card, EXAMPLE card, optional "Did you know?" line, follow line

STYLES: the same style list as the English videos is used (config.json -> "styles", shared at the
top level, or "idiom" -> "styles" for idiom-only looks). Every video gets one style:
    "style_mode": "cycle"   style 1, style 2, ... then back to style 1
    "style_mode": "random"  a random style per video (never the same one twice in a row)

CSV columns (header row required):
    idiom      e.g. Break the ice
    meaning    e.g. To start a conversation in an awkward social situation
    example    e.g. He told a joke to break the ice at the meeting.
    origin     (optional) a short fun fact; shown under the example as "Did you know? ..."
The idiom inside the example is highlighted in yellow automatically. To highlight something
different, wrap it in *stars* yourself.

Install:
    python -m pip install pillow numpy
    ffmpeg must be on your PATH (needed for audio and H.264 encoding)

Run:
    python idiom_short_generator.py
    python idiom_short_generator.py --input idioms.csv --output videos_idioms
    python idiom_short_generator.py --preview            (PNG stills only, very fast)
    python idiom_short_generator.py --style-start 2      (cycle begins at the 3rd style)
    python idiom_short_generator.py --no-tts             (skip generated speech)
Optional speech uses edge-tts (install with `python -m pip install edge-tts`); the first run needs
internet access and generated clips are cached in Audio/TTS.
"""
import argparse
import copy
import csv
import io
import os
import re
import sys
import urllib.error
import urllib.request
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

IDIOM_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": os.path.join(PROJECT_ROOT, "Input", "Idioms", "idioms.csv"),
    "cache_file": os.path.join(PROJECT_ROOT, "Testing", "idiom_sheet_cache.csv"),
    "durations": [5.5, 8.0],        # [idiom scene, meaning scene] in seconds
    "countdown_start": 2.0,         # seconds into the first scene when "3" appears
    "title": "IDIOM OF THE DAY",
    "prompt": "Can you guess the meaning?",
    "means_label": "MEANS",
    "example_label": "EXAMPLE",
    "origin_prefix": "Did you know? ",
    "follow_text": "Follow for a new idiom every day",
    "tts": {
        "read_idiom": True,
        "read_meaning": True,
        "read_example": True,
        "read_origin": False,
        "gap": 0.35,
        "phrases": {
            "idiom_of_the_day": "Idiom of the day!",
            "guess_meaning": "Can you guess the meaning?",
            "it_means": "It means...",
            "for_example": "For example...",
            "outro": "Follow for a new idiom every day!",
        },
    },
}

REQUIRED = ["idiom", "meaning", "example"]

# Your own voice recordings (put the files in this folder). config.json -> "idiom" -> "voice" overrides this.
#   scene: "question" (the idiom part) or "answer" (the meaning part)
#   at: start time in seconds inside that scene (negative = seconds before its end)   end_at: when the clip should END
IDIOM_VOICE_DEFAULTS = {
    "enabled": True,
    "folder": "Audio/Voice/Idiom",
    "gain": 1.0,
    "effects_scale": 0.5,            # beeps/ticks are scaled by this while the voice is on (0 = no beeps)
    "music_duck": 0.45,              # background music drops to this level under a voice line (1 = off)
    "clips": [
        {"file": "idiom_of_the_day", "scene": "question", "at": 0.25},    # "Idiom of the day!"
        {"file": "guess_meaning", "scene": "question", "at": 1.65},       # "Can you guess the meaning?"
        {"file": "it_means", "scene": "answer", "end_at": 0.4},           # "It means..." (ends as the meaning appears)
        {"file": "for_example", "scene": "answer", "at": 0.65},           # "For example..." (optional)
        {"file": "outro", "scene": "answer", "at": -3.0},                 # "Follow for a new idiom every day!" (optional)
    ],
}


def cfg_idiom():
    return eg.CONFIG["idiom"]


def left_spaced(d, text, x, cy, font, spacing, fill):
    for ch in text:
        d.text((x, cy), ch, font=font, fill=fill, anchor="lm")
        x += font.getlength(ch) + spacing


def auto_highlight(example, idiom):
    """Wrap the idiom in *stars* inside the example, unless the user already did."""
    if "*" in example:
        return example
    match = re.search(re.escape(idiom.strip()), example, flags=re.IGNORECASE)
    if not match:
        return example
    a, b = match.span()
    return example[:a] + "*" + example[a:b] + "*" + example[b:]


def draw_title(d, text):
    """Spaced Bebas Neue title that shrinks until it fits."""
    P = eg.P
    size = 28
    while size > 14:
        font = eg.get_font("bebas", 400, P(size))
        spacing = 0.16 * P(size)
        width = sum(font.getlength(ch) for ch in text) + spacing * (len(text) - 1)
        if width <= P(300):
            break
        size -= 1
    eg.spaced_text(d, text, eg.W / 2, P(67), font, spacing, eg.COL["navy"])


# ---------------------------------------------------------------- scene 1: the idiom

def build_idiom_scene(row, base):
    P, COL = eg.P, eg.COL
    conf = cfg_idiom()
    static = base.copy()
    d = eg.ImageDraw.Draw(static)
    draw_title(d, conf["title"])
    prompt_font = eg.fit_font("bebas", 400, P(26), conf["prompt"], P(300))
    d.text((eg.W / 2, P(112)), conf["prompt"], font=prompt_font, fill=COL["navy"], anchor="mm")

    # big idiom card
    text = row["idiom"].strip()
    inner_w = P(312 - 6 - 48)
    for size in range(54, 27, -2):
        font = eg.get_font("fredoka", 700, P(size))
        lines = eg.wrap_plain(text, font, inner_w)
        if len(lines) <= 3:
            break
    line_h = P(size * 1.12)
    card_h = max(P(190), len(lines) * line_h + P(76))
    card = eg.rounded_sprite(P(312), card_h, P(24), COL["cream"], COL["navy"], P(3))
    cd = eg.ImageDraw.Draw(card)
    for i, line in enumerate(lines):
        y = card_h / 2 + (i - (len(lines) - 1) / 2) * line_h
        cd.text((P(156), y), line, font=font, fill=COL["navy"], anchor="mm")
    anims = [eg.Anim(card, P(24), P(170), delay=0.2)]
    logo = eg.build_logo_layer(0.0)
    if logo:
        anims.append(logo)

    # 3 - 2 - 1 counter (same as the quiz videos)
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
        anims.append(eg.Anim(
            sprite, eg.W / 2 - diameter / 2, P(506),
            delay=start + i, until=None if last else start + i + 1, fade=(i == 0),
        ))
    return eg.Scene(static, anims, conf["durations"][0])


# ---------------------------------------------------------------- scene 2: the meaning

def build_meaning_scene(row, base):
    P, COL = eg.P, eg.COL
    conf = cfg_idiom()
    static = base.copy()
    d = eg.ImageDraw.Draw(static)

    idiom = row["idiom"].strip()
    title_font = eg.fit_font("fredoka", 700, P(30), idiom, P(300))
    d.text((eg.W / 2, P(80)), idiom, font=title_font, fill=COL["navy"], anchor="mm")

    meaning = row["meaning"].strip()
    example = auto_highlight(row["example"].strip(), idiom)
    origin = row.get("origin", "").strip()
    origin_label = conf["origin_prefix"].strip().rstrip("?:!").upper()
    ex_words = eg.parse_marks(example)

    # shrink all three blocks together until the stack fits above the follow line
    for step in range(0, 9):
        scale = 1.0 - 0.05 * step
        m_size, e_size, o_size = round(28 * scale), round(26 * scale), round(18 * scale)
        m_font = eg.get_font("fredoka", 600, P(m_size))
        m_lines = eg.wrap_plain(meaning, m_font, P(272))
        m_lh = P(m_size * 1.25)
        m_h = P(22) + P(22) + P(12) + len(m_lines) * m_lh + P(24)

        e_font = eg.get_font("fredoka", 500, P(e_size))
        e_lines = eg.wrap_words(ex_words, e_font, e_font, P(266))
        e_lh = P(e_size * 1.3)
        e_h = P(3 + 22) + P(22) + P(10) + len(e_lines) * e_lh + P(24 + 3)

        o_font = eg.get_font("fredoka", 500, P(o_size))
        o_lines = eg.wrap_plain(origin, o_font, P(280)) if origin else []
        o_lh = P(o_size * 1.3)
        o_h = P(12 + 18 + 6 + 12) + len(o_lines) * o_lh if o_lines else 0

        total = m_h + P(16) + e_h + ((P(14) + o_h) if o_lines else 0)
        if total <= P(506 - 120):
            break

    label_font = eg.get_font("poppins", 800, P(15))
    spacing = 0.14 * P(15)

    # green meaning card
    meaning_card = eg.rounded_sprite(P(312), m_h, P(22), COL["green"])
    md = eg.ImageDraw.Draw(meaning_card)
    left_spaced(md, conf["means_label"], P(20), P(22) + P(11), label_font, spacing, COL["white"])
    y = P(22) + P(22) + P(12)
    for i, line in enumerate(m_lines):
        md.text((P(20), y + (i + 0.5) * m_lh), line, font=m_font, fill=COL["white"], anchor="lm")

    # cream example card
    example_card = eg.rounded_sprite(P(312), e_h, P(22), COL["cream"], COL["navy"], P(3))
    ed = eg.ImageDraw.Draw(example_card)
    left_spaced(ed, conf["example_label"], P(23), P(25) + P(11), label_font, spacing, COL["navy"])
    y = P(25) + P(22) + P(10)
    for i, line in enumerate(e_lines):
        eg.draw_rich_line(ed, line, P(23), y + (i + 0.5) * e_lh, e_font, e_font, P(e_size), "hl")

    my = P(120)
    ey = my + m_h + P(16)
    anims = [
        eg.Anim(meaning_card, P(24), my, delay=0.1),
        eg.Anim(example_card, P(24), ey, delay=0.7),
    ]
    logo = eg.build_logo_layer(conf["durations"][0])      # keeps moving from the first scene
    if logo:
        anims.append(logo)

    if o_lines:
        origin_sprite = eg.rounded_sprite(P(312), o_h, P(18), COL["navy"], COL["yellow"], P(2))
        od = eg.ImageDraw.Draw(origin_sprite)
        origin_label_font = eg.get_font("poppins", 800, P(12))
        od.text((P(16), P(12)), origin_label, font=origin_label_font, fill=COL["yellow"], anchor="lm")
        text_y = P(12 + 18 + 6)
        for i, line in enumerate(o_lines):
            od.text((P(16), text_y + (i + 0.5) * o_lh), line, font=o_font, fill=COL["white"], anchor="lm")
        anims.append(eg.Anim(origin_sprite, P(24), ey + e_h + P(14), delay=1.0))

    follow_delay = max(1.6, IDIOM_FOLLOW_DELAY)
    follow, icons = eg.build_social_follow_block(eg.CONFIG.get("branding", {}), origin=(P(24), P(510)), delay=follow_delay)
    anims.append(eg.Anim(follow, P(24), P(510), delay=follow_delay))
    if icons:
        anims.append(icons)
    return eg.Scene(static, anims, conf["durations"][1])


def build_scenes(row, base):
    return [build_idiom_scene(row, base), build_meaning_scene(row, base)]


# ---------------------------------------------------------------- audio

IDIOM_TTS_LAYOUT = []
IDIOM_FOLLOW_DELAY = 2.3
IDIOM_DYNAMIC_CUE_TIMES = {}
IDIOM_VOICE_SETTINGS = None


def plan_idiom_voice(q_len, a_len):
    settings = IDIOM_VOICE_SETTINGS or eg.voice_settings("idiom", IDIOM_VOICE_DEFAULTS)
    clips = []
    for clip in settings.get("clips", []):
        if not isinstance(clip, dict):
            continue
        item = dict(clip)
        phrase_key = clip.get("_tts_phrase_key", clip.get("file"))
        if phrase_key == "for_example" and any(part.get("kind") == "read_example"
                                                for part in IDIOM_TTS_LAYOUT):
            item.pop("end_at", None)
            item["at"] = IDIOM_DYNAMIC_CUE_TIMES.get("for_example", 0.45)
        elif any(part["scene"] == str(clip.get("scene", "question")).lower()
               for part in IDIOM_TTS_LAYOUT) and "end_at" in item and phrase_key != "outro":
            item.pop("end_at")
            item["at"] = 0.15
        clips.append(item)
    for part in IDIOM_TTS_LAYOUT:
        clips.append({"file": part["path"], "scene": part["scene"], "at": part["at"]})
    return eg.plan_voice(dict(settings, clips=clips), q_len, a_len)


def attach_idiom_tts(row):
    if NO_TTS or tts_helper is None or not cfg_idiom().get("voice", {}).get("enabled", True):
        return
    opts = tts_helper.for_video(tts_helper.settings(eg.CONFIG, "idiom"))
    if not opts.get("enabled", True):
        return
    voice = eg.voice_settings("idiom", IDIOM_VOICE_DEFAULTS)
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
        ("question", [row.get("idiom", "")], "read_idiom"),
        ("answer", [row.get("meaning", ""), row.get("example", ""), row.get("origin", "")],
         ("read_meaning", "read_example", "read_origin")),
    ):
        for index, text in enumerate(values):
            selected = opts.get(flag[index]) if isinstance(flag, tuple) else opts.get(flag)
            if not selected or not text:
                continue
            path = tts_helper.speak(text, opts)
            if path:
                parts.append({"scene": scene, "path": path, "kind": flag[index] if isinstance(flag, tuple) else flag})
    row["_tts_parts"] = parts


def prepare_idiom_tts_timing(row):
    global IDIOM_TTS_LAYOUT, IDIOM_FOLLOW_DELAY, IDIOM_DYNAMIC_CUE_TIMES, IDIOM_VOICE_SETTINGS
    IDIOM_VOICE_SETTINGS = row.get("_voice_settings") or eg.voice_settings("idiom", IDIOM_VOICE_DEFAULTS)
    parts = row.get("_tts_parts") or []
    if not parts:
        IDIOM_TTS_LAYOUT = []
        IDIOM_FOLLOW_DELAY = 1.6
        IDIOM_DYNAMIC_CUE_TIMES = {}
        return
    conf = cfg_idiom()
    q_len, a_len = conf["durations"]
    settings = IDIOM_VOICE_SETTINGS
    folder = str(settings.get("folder", ""))
    folder = folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))
    opts = tts_helper.settings(eg.CONFIG, "idiom") if tts_helper else {}
    gap = float(opts.get("gap", 0.35))
    layout = []
    scene_parts = {scene: [p for p in parts if p["scene"] == scene] for scene in ("question", "answer")}
    q_at = 0.35
    for clip in settings.get("clips", []):
        if (not isinstance(clip, dict) or str(clip.get("scene", "question")).lower() != "question"
                or clip.get("_tts_phrase_key", clip.get("file")) == "outro"):
            continue
        audio = eg.load_voice_clip(folder, clip.get("file"))
        if not audio:
            continue
        _, seconds = audio
        q_at = max(q_at, float(clip.get("at", 0.0)) + seconds)
    for part in scene_parts["question"]:
        data = eg.decode_voice_file(part["path"])
        if data is None:
            continue
        layout.append(dict(part, at=q_at + gap))
        q_at += len(data) / eg.SAMPLE_RATE + gap

    answer_at = 0.35
    cue_ends = {}
    cue_lengths = {}
    for clip in settings.get("clips", []):
        if (not isinstance(clip, dict) or str(clip.get("scene", "question")).lower() != "answer"
                or clip.get("_tts_phrase_key", clip.get("file")) == "outro"):
            continue
        audio = eg.load_voice_clip(folder, clip.get("file"))
        if not audio:
            continue
        _, seconds = audio
        name = os.path.splitext(str(clip.get("_tts_phrase_key", clip.get("file", ""))))[0]
        cue_ends[name] = max(cue_ends.get(name, 0.0), float(clip.get("at", 0.15)) + seconds)
        cue_lengths[name] = seconds
    answer_at = max(answer_at, cue_ends.get("it_means", 0.15) + gap)
    IDIOM_DYNAMIC_CUE_TIMES = {}
    for part in scene_parts["answer"]:
        if part["kind"] == "read_example":
            cue_at = max(answer_at, float(next(
                (clip.get("at", 0.45) for clip in settings.get("clips", [])
                 if isinstance(clip, dict)
                 and clip.get("_tts_phrase_key", clip.get("file")) == "for_example"), 0.45)))
            IDIOM_DYNAMIC_CUE_TIMES["for_example"] = cue_at
            answer_at = cue_at + cue_lengths.get("for_example", 0.0) + gap
        data = eg.decode_voice_file(part["path"])
        if data is None:
            continue
        layout.append(dict(part, at=answer_at))
        answer_at += len(data) / eg.SAMPLE_RATE + gap

    digits = len(eg.CONFIG["countdown"]["digits"])
    if scene_parts["question"]:
        conf["countdown_start"] = max(float(conf["countdown_start"]), q_at + 0.35)
        q_len = max(q_len, conf["countdown_start"] + digits + 0.5)
    if scene_parts["answer"]:
        speech_end = answer_at - gap
        IDIOM_FOLLOW_DELAY = max(1.6, speech_end + 0.15)
        outro = next((clip for clip in settings.get("clips", [])
                      if isinstance(clip, dict)
                      and clip.get("_tts_phrase_key", clip.get("file")) == "outro"), None)
        outro_seconds = 0.0
        if outro:
            audio = eg.load_voice_clip(folder, outro.get("file"))
            if audio:
                outro_seconds = audio[1]
        a_len = max(a_len, speech_end + max(4.0, 3.2 + outro_seconds))
    conf["durations"] = [round(q_len, 2), round(a_len, 2)]
    IDIOM_TTS_LAYOUT = layout


def build_audio(path):
    conf = cfg_idiom()
    audio = eg.CONFIG["audio"]
    q_len, a_len = conf["durations"]
    sr = eg.SAMPLE_RATE
    buf = np.zeros(int((q_len + a_len + 0.5) * sr))
    vol = audio["volume"]
    voice = plan_idiom_voice(q_len, a_len)
    if voice["on"]:
        vol = vol * voice["scale"]                                             # the voice leads, beeps sit underneath
    start = conf["countdown_start"]
    digits = len(eg.CONFIG["countdown"]["digits"])

    eg.add_tone(buf, 0.2, 520, 0.08, vol * 0.25, decay=40)                     # idiom card
    if audio.get("riser", True):
        eg.add_riser(buf, start, digits, 220, 880, vol * 0.18)
    if audio.get("clock_ticks", True):
        for k in range(digits * 2):
            eg.add_tone(buf, start + 0.5 * k + 0.25, 1900 if k % 2 == 0 else 1500, 0.05, vol * 0.3, decay=120)
    for i, hz in enumerate(audio["tick_hz"][:digits]):
        eg.add_tone(buf, start + i, hz, 0.18, vol * 0.7, decay=14)
    if audio.get("whoosh", True):
        eg.add_whoosh(buf, max(start + digits, q_len - 0.5), 0.5, vol * 0.5)

    if not voice["on"]:                                                        # the voice replaces the ding
        eg.add_tone(buf, q_len + 0.1, 1046.5, 0.5, vol * 0.6, decay=6)         # meaning ding
        eg.add_tone(buf, q_len + 0.2, 1568.0, 0.6, vol * 0.5, decay=6)
    eg.add_tone(buf, q_len + 0.7, 520, 0.08, vol * 0.25, decay=40)             # example card
    if row_has_origin.get("value"):
        eg.add_tone(buf, q_len + 1.5, 520, 0.08, vol * 0.25, decay=40)         # did-you-know line

    eg.mix_music_ducked(buf, float(q_len + a_len), script_name="idiom", plan=voice)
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


row_has_origin = {"value": False}


# ---------------------------------------------------------------- main

def check_row(row, number):
    missing = [key for key in REQUIRED if not str(row.get(key, "")).strip()]
    if missing:
        raise SystemExit(f"Row {number}: missing value for {', '.join(missing)}")


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "idiom"


def load_csv_text(args, conf):
    if args.input:
        source = args.input
        if source.lower().startswith(("http://", "https://")):
            cache = os.path.join(HERE, conf["cache_file"])
            try:
                text = eg.download_sheet(source, cache)
                return text, "your Google Sheet"
            except eg.SheetError as err:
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
            return eg.download_sheet(url, cache), "your Google Sheet"
        except eg.SheetError as err:
            problem = str(err)
            print(f"Sheet problem: {problem}")
        if os.path.exists(cache):
            print(f"Using the last downloaded copy ({conf['cache_file']}) instead.")
            with open(cache, encoding="utf-8-sig", newline="") as handle:
                return handle.read(), "the saved copy of your sheet"
    raise SystemExit(problem or "No data: add \"sheet_url\" under \"idiom\" in config.json, or use --input idioms.csv")


def main():
    default_output = os.path.join(PROJECT_ROOT, "Output", "Idioms")
    parser = argparse.ArgumentParser(description="Generate short-form idiom meaning videos.")
    parser.add_argument("--input", default=None, help="CSV file with idiom rows or Google Sheet CSV export URL.")
    parser.add_argument("--output", default=default_output, help="Folder for generated MP4 files.")
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"), help="Optional JSON file that overrides the defaults.")
    parser.add_argument("--fonts", default=None, help="Folder that holds the .ttf files (default: project fonts folder).")
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
    parser.add_argument("--style-start", type=int, default=0, help="Which style the cycle starts on (0 = first).")
    parser.add_argument("--no-tts", action="store_true", help="Do not generate voice with edge-tts.")
    args = parser.parse_args()
    global NO_TTS
    NO_TTS = args.no_tts

    if not os.path.isabs(args.output):
        args.output = os.path.abspath(os.path.join(PROJECT_ROOT, args.output))
    if not os.path.isabs(args.config):
        args.config = os.path.abspath(os.path.join(PROJECT_ROOT, args.config))

    config = eg.apply_script_overrides(eg.load_config(args.config), "idiom")
    config["idiom"] = eg.deep_merge(copy.deepcopy(IDIOM_DEFAULTS), config.get("idiom", {}))
    durations = config["idiom"]["durations"]
    if not (isinstance(durations, list) and len(durations) == 2 and all(x > 0 for x in durations)):
        print("Note: idiom.durations must be two numbers. Using defaults.")
        config["idiom"]["durations"] = list(IDIOM_DEFAULTS["durations"])
    config["video"]["durations"] = config["idiom"]["durations"]     # the encoder reads this
    config["countdown"]["start_at"] = config["idiom"]["countdown_start"]
    eg.configure(config)
    eg.FONT_DIRS.insert(0, args.fonts or os.path.join(PROJECT_ROOT, config["fonts_dir"]))

    text, source = load_csv_text(args, config["idiom"])
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise SystemExit("The CSV has no idiom rows.")
    print(f"Read {len(rows)} idiom(s) from {source}.")

    styles, mode = eg.get_styles(config, "idiom")
    base_cache, last = {}, None
    print(f"Styles loaded: {[s.get('name') for s in styles]} (mode: {mode})")
    base_durations = list(config["idiom"]["durations"])
    base_countdown = float(config["idiom"]["countdown_start"])
    for i, row in enumerate(rows, 1):
        check_row(row, i)
        row_has_origin["value"] = bool(row.get("origin", "").strip())

        if styles:
            idx = eg.pick_style_index(len(styles), i - 1 + args.style_start, mode, last)
            last = idx
            style = styles[idx]
            eg.configure(eg.build_style_config(config, style))      # colors/branding for this video
            if idx not in base_cache:
                base_cache[idx] = eg.make_base()                     # background cached per style
            base = base_cache[idx]
            print(f"Row {i}: style '{style.get('name', idx)}'")
        else:
            eg.configure(config)
            base = base_cache.setdefault(None, eg.make_base())

        eg.CONFIG["idiom"]["durations"] = list(base_durations)
        eg.CONFIG["idiom"]["countdown_start"] = base_countdown
        attach_idiom_tts(row)
        prepare_idiom_tts_timing(row)
        if args.preview:
            scenes = build_scenes(row, base)
            os.makedirs(args.output, exist_ok=True)
            a = os.path.join(args.output, f"preview_{i:03d}_idiom.png")
            b = os.path.join(args.output, f"preview_{i:03d}_meaning.png")
            scenes[0].render(eg.CONFIG["idiom"]["countdown_start"] + 0.5).save(a)
            scenes[1].render(4.0).save(b)
            print(f"Created: {a}\nCreated: {b}")
        else:
            path = os.path.join(args.output, f"idiom_{i:03d}_{slug(row['idiom'])}.mp4")
            eg.make_video(row, path, base, scenes_fn=build_scenes, audio_fn=build_audio)
            print(f"Created: {path}")

    if eg.MISSING_FONTS:
        print("\nNote: font files not found for: " + ", ".join(sorted(eg.MISSING_FONTS)) +
              ". A plain system font was used. See english_short_generator.py for the .ttf names.")


if __name__ == "__main__":
    main()