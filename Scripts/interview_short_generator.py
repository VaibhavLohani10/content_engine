"""
Interview English Shorts Generator
Creates 9:16 (1080x1920) "would this answer get you hired?" videos from every row of a CSV / Google Sheet.
Same look, fonts, styles, branding, music and voice engine as the other English videos, so keep
english_short_generator.py AND wrong_right_short_generator.py in the same Scripts folder.

Flow of each video (about 14 seconds):
  1. Question - the INTERVIEWER'S QUESTION, a WEAK answer (red), optional picture, "Would this get you hired?", 3-2-1
  2. Answer   - the weak answer struck through, the STRONG answer (green), a "WHY IT WORKS" card, follow line

CSV / GOOGLE SHEET COLUMNS (first row = headers; use a new tab):
    question        e.g. Tell me about yourself.
    weak_answer     e.g. I am *hard working* and *honest* person.
    strong_answer   e.g. I'm a *marketing graduate* with two years of experience in *social media*.
    tip             (optional) e.g. Give facts, not adjectives. Interviewers hear "hard working" all day.
    image           (optional) a picture file name from Input/Interview/Images/  e.g. handshake.png
    image_prompt    (optional) a text description; with --gemini the picture is made by the Gemini API
    question_audio  (optional) a voice file that reads this row's question aloud
    answer_audio    (optional) a voice file that reads this row's strong answer aloud
  Wrap the mistake / the fix in *stars*, same as the wrong-vs-correct videos.

PICTURES (all optional - a row without one simply has no picture):
  * Static: save your own image in  Input/Interview/Images/  and write its file name in the "image" column.
    If the column is empty, a file named like the row (001.png, 002.jpg ...) is used when it exists.
  * Gemini (optional, not needed): run with  --gemini  after setting the environment variable GEMINI_API_KEY.
    Rows that have an "image_prompt" and no picture yet get one generated and saved into the same
    Images folder, so it is only generated once and you can replace it by hand later.

VOICE (optional, same system as the other scripts) - put recordings in  Audio/Voice/Interview/ :
    interviewer_asks    "The interviewer asks..."
    would_you_get_hired "Would this answer get you hired?"
    say_this_instead    "Try this instead!"
    why_it_works        "Why it works?"
  plus optional per-row files named in question_audio / answer_audio.
  Run with --tts to create missing question/answer clips and fixed phrases with edge-tts.

Run:
    python interview_short_generator.py
    python interview_short_generator.py --input interview.csv --output videos_interview
    python interview_short_generator.py --preview        (PNG stills only, very fast)
    python interview_short_generator.py --limit 3 --gemini
    python interview_short_generator.py --tts --limit 2
"""
import argparse
import base64
import copy
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
try:
    import english_short_generator as eg
    import Wrong_right_short_generator as wr
except ImportError:
    raise SystemExit("english_short_generator.py and Wrong_right_short_generator.py must be in the same folder "
                     "as this script.")
try:
    import tts_helper
except ImportError:
    tts_helper = None

IV_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": os.path.join(PROJECT_ROOT, "Input", "Interview", "interview.csv"),
    "cache_file": os.path.join(PROJECT_ROOT, "Testing", "interview_sheet_cache.csv"),
    "images_dir": "Input/Interview/Images",
    "durations": [6.0, 8.0],
    "countdown_start": 2.5,
    "title": "INTERVIEW ENGLISH",
    "prompt": "Would this get you hired?",
    "answer_title": "SAY THIS INSTEAD",
    "question_label": "INTERVIEWER ASKS",
    "wrong_label": "WEAK",
    "correct_label": "STRONG",
    "why_label": "WHY IT WORKS",
    "example_prefix": "",
    "follow_text": "Follow for a new interview tip",
    "wrong_color": [214, 45, 60],
    "image_height": 96,                    # picture banner height (0 = never show pictures)
    "office_decor": {                      # faint office icons (briefcase, laptop, coffee ...) behind the cards
        "enabled": True,
        "opacity": 0.2,                   # 0.05 = barely there, 0.3 = bold
        "size": 36,                        # icon size
        "icons": ["briefcase", "laptop", "coffee", "clipboard", "tie", "chart", "badge", "bulb"],
    },
    "style_mode": "cycle",
    "styles": [                            # office colours; replace with your own list in config.json -> "interview" -> "styles"
        {"name": "office-navy-teal",
         "colors": {"office_bg": [236, 244, 247], "office_pattern": [196, 214, 222],
                    "office_band": [14, 94, 111], "office_line": [12, 36, 56]},
         "background": {"base_color": "office_bg", "dot_color": "office_pattern", "band_color": "office_band",
                        "outline_color": "office_line", "pattern": "grid", "show_border": True}},
        {"name": "office-charcoal-gold",
         "colors": {"office_bg": [246, 244, 238], "office_pattern": [214, 208, 190],
                    "office_band": [43, 48, 58], "office_line": [27, 31, 40]},
         "background": {"base_color": "office_bg", "dot_color": "office_pattern", "band_color": "office_band",
                        "outline_color": "office_line", "pattern": "plus", "show_border": True}},
        {"name": "office-corporate-blue",
         "colors": {"office_bg": [231, 238, 250], "office_pattern": [186, 202, 232],
                    "office_band": [31, 68, 150], "office_line": [15, 30, 82]},
         "background": {"base_color": "office_bg", "dot_color": "office_pattern", "band_color": "office_band",
                        "outline_color": "office_line", "pattern": "dots", "show_border": True}},
        {"name": "office-wood-warm",
         "colors": {"office_bg": [250, 240, 228], "office_pattern": [232, 208, 178],
                    "office_band": [139, 84, 46], "office_line": [66, 38, 22]},
         "background": {"base_color": "office_bg", "dot_color": "office_pattern", "band_color": "office_band",
                        "outline_color": "office_line", "pattern": "diagonal", "show_border": True}},
    ],
    "gemini": {
        "model": "gemini-2.5-flash-image",   # change if Google renames the image model
        "style_hint": "flat colourful illustration, no text, no letters, clean background",
    },
    "voice": {
        "enabled": True,
        "folder": "Audio/Voice/Interview",
        "files": {                              # engine slots -> your file names
            "dont_say_this": "interviewer_asks",
            "can_you_fix_it": "would_you_get_hired",
            "instead_say_this": "say_this_instead",
            "why": "why_it_works",
        },
        "gain": 1.0, "gap": 0.15, "effects_scale": 0.5, "music_duck": 0.45,
    },
}

ALIASES = {
    "question": ("question", "interview_question", "q"),
    "weak_answer": ("weak_answer", "weak", "wrong", "bad_answer"),
    "strong_answer": ("strong_answer", "strong", "correct", "good_answer"),
    "tip": ("tip", "why", "explanation", "reason"),
    "image": ("image", "picture", "img"),
    "image_prompt": ("image_prompt", "picture_prompt", "prompt"),
    "question_audio": ("question_audio", "question_voice"),
    "answer_audio": ("answer_audio", "answer_voice"),
}
REQUIRED = ["question", "weak_answer", "strong_answer"]
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
VOICE_PHRASES = {
    "dont_say_this": "The interviewer asks...",
    "can_you_fix_it": "Would this answer get you hired?",
    "instead_say_this": "Try this instead!",
    "why": "Why it works?",
}


def cfg():
    return eg.CONFIG["wrongright"]          # wr's helpers read this key; main() puts the interview settings there


# ---------------------------------------------------------------- office wallpaper (flat icons drawn in code)

def _icon(d, kind, c, lw):
    """One flat office icon inside a 100 x 100 box, drawn with colour c and line width lw."""
    if kind == "briefcase":
        d.rounded_rectangle((10, 32, 90, 84), 9, outline=c, width=lw)
        d.arc((34, 14, 66, 48), 180, 360, fill=c, width=lw)
        d.line((10, 54, 90, 54), fill=c, width=lw)
        d.rectangle((44, 49, 56, 61), fill=c)
    elif kind == "laptop":
        d.rounded_rectangle((20, 22, 80, 66), 5, outline=c, width=lw)
        d.polygon([(8, 74), (92, 74), (84, 84), (16, 84)], outline=c, width=lw)
        d.line((38, 44, 46, 52, 62, 36), fill=c, width=lw)
    elif kind == "coffee":
        d.rounded_rectangle((18, 42, 68, 84), 8, outline=c, width=lw)
        d.arc((58, 48, 86, 74), 270, 90, fill=c, width=lw)
        for x in (31, 43, 55):
            d.arc((x - 5, 14, x + 5, 30), 90, 270, fill=c, width=max(2, lw - 1))
            d.arc((x - 5, 26, x + 5, 40), 270, 90, fill=c, width=max(2, lw - 1))
    elif kind == "clipboard":
        d.rounded_rectangle((22, 18, 78, 90), 7, outline=c, width=lw)
        d.rounded_rectangle((36, 10, 64, 28), 5, fill=c)
        for y in (44, 58, 72):
            d.line((34, y, 66, y), fill=c, width=lw)
    elif kind == "tie":
        d.polygon([(40, 12), (60, 12), (56, 28), (44, 28)], fill=c)
        d.polygon([(44, 28), (56, 28), (68, 82), (50, 92), (32, 82)], outline=c, width=lw)
    elif kind == "chart":
        d.line((14, 14, 14, 86, 90, 86), fill=c, width=lw)
        for x, top in ((28, 56), (46, 38), (64, 62), (80, 24)):
            d.rectangle((x - 6, top, x + 6, 82), fill=c)
    elif kind == "badge":
        d.rounded_rectangle((20, 14, 80, 88), 8, outline=c, width=lw)
        d.rounded_rectangle((40, 20, 60, 26), 3, fill=c)
        d.ellipse((38, 38, 62, 62), outline=c, width=lw)
        d.line((30, 74, 70, 74), fill=c, width=lw)
    elif kind == "bulb":
        d.ellipse((24, 10, 76, 62), outline=c, width=lw)
        d.rectangle((38, 66, 62, 74), outline=c, width=lw)
        d.rectangle((42, 78, 58, 86), fill=c)
        d.line((42, 44, 50, 36, 58, 44), fill=c, width=lw)


def office_base(base, conf):
    """The page background with faint office icons tiled over it (cards are drawn on top, so the icons peek
    out around them)."""
    decor = conf.get("office_decor") or {}
    if not decor.get("enabled", True):
        return base
    P, COL = eg.P, eg.COL
    kinds = decor.get("icons") or ["briefcase"]
    bg_cfg = eg.CONFIG.get("background", {})
    color = COL.get(bg_cfg.get("band_color"), COL["navy"])
    alpha = int(255 * float(decor.get("opacity", 0.16)))
    size = P(float(decor.get("size", 36)))
    step = int(size * 2.1)
    cell = 100
    sprites = {}
    for k in kinds:
        big = eg.Image.new("RGBA", (cell, cell), (0, 0, 0, 0))
        _icon(eg.ImageDraw.Draw(big), k, tuple(color) + (255,), 5)
        big = big.resize((size, size), eg.Image.LANCZOS)
        a = big.getchannel("A").point(lambda v: int(v * alpha / 255))
        big.putalpha(a)
        sprites[k] = big
    layer = eg.Image.new("RGBA", base.size, (0, 0, 0, 0))
    n = 0
    for row_i, y in enumerate(range(-step // 2, base.size[1], step)):
        for x in range(-step // 2 + (step // 2 if row_i % 2 else 0), base.size[0], step):
            spr = sprites[kinds[(n + row_i * 3) % len(kinds)]].rotate(((n * 37) % 25) - 12, expand=True,
                                                                         resample=eg.Image.BICUBIC)
            layer.alpha_composite(spr, (max(0, x), max(0, y))) if x >= 0 and y >= 0 else None
            n += 1
    # keep the yellow frame / border area clean: icons only inside the inner page
    out = base.convert("RGBA")
    m = P(26)
    mask = eg.Image.new("L", base.size, 0)
    eg.ImageDraw.Draw(mask).rectangle((m, P(138), base.size[0] - m, base.size[1] - m), fill=255)   # title area stays clean
    layer.putalpha(eg.Image.composite(layer.getchannel("A"), eg.Image.new("L", base.size, 0), mask))
    out.alpha_composite(layer)
    return out.convert(base.mode)


# ---------------------------------------------------------------- pictures

def images_dir(conf):
    d = conf.get("images_dir", "Input/Interview/Images")
    return d if os.path.isabs(d) else os.path.abspath(os.path.join(PROJECT_ROOT, d))


def find_image(row, conf):
    folder = images_dir(conf)
    names = []
    if row.get("image"):
        names.append(row["image"])
    names += [f"{row['_index']:03d}{e}" for e in IMG_EXTS]
    for name in names:
        path = name if os.path.isabs(name) else os.path.join(folder, name)
        if os.path.isfile(path):
            return path
        if not os.path.splitext(name)[1]:
            for e in IMG_EXTS:
                if os.path.isfile(path + e):
                    return path + e
    if row.get("image"):
        eg.note_once(f"Note: picture '{row['image']}' was not found in {folder} - that video has no picture.")
    return None


def gemini_image(prompt, out_path, conf):
    """Ask the Gemini API for one picture and save it. Returns True on success. Never raises."""
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        eg.note_once("Note: --gemini needs the GEMINI_API_KEY environment variable - pictures skipped.")
        return False
    g = conf.get("gemini", {})
    model = g.get("model", "gemini-2.5-flash-image")
    text = f"{prompt}. {g.get('style_hint', '')}".strip()
    body = json.dumps({"contents": [{"parts": [{"text": text}]}]}).encode()
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body, headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.load(resp)
        for part in data["candidates"][0]["content"]["parts"]:
            blob = part.get("inlineData") or part.get("inline_data")
            if blob and blob.get("data"):
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                with open(out_path, "wb") as handle:
                    handle.write(base64.b64decode(blob["data"]))
                return True
        print("Note: Gemini returned no picture for this row.")
    except (urllib.error.URLError, OSError, KeyError, IndexError, ValueError) as exc:
        print(f"Note: Gemini picture failed ({exc}) - the video is made without it.")
    return False


def banner(path, w, h, border, color):
    """Picture cropped to fill a rounded w x h banner with a coloured border."""
    img = eg.Image.open(path).convert("RGB")
    scale = max(w / img.width, h / img.height)
    img = img.resize((max(w, round(img.width * scale)), max(h, round(img.height * scale))), eg.Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    img = img.crop((left, top, left + w, top + h)).convert("RGBA")
    ss = 3
    mask = eg.Image.new("L", (w * ss, h * ss), 0)
    eg.ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), eg.P(18) * ss, fill=255)
    mask = mask.resize((w, h), eg.Image.LANCZOS)
    frame = eg.rounded_sprite(w, h, eg.P(18), (0, 0, 0, 0), color, border)
    out = eg.Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    out.alpha_composite(frame)
    return out


# ---------------------------------------------------------------- scene 1: the interview question + weak answer

def build_question_scene(row, base):
    P, COL = eg.P, eg.COL
    conf = cfg()
    R = wr.red()
    static = base.copy()
    d = eg.ImageDraw.Draw(static)
    wr.draw_title(d, conf["title"])
    prompt_font = eg.fit_font("bebas", 400, P(26), conf["prompt"], P(300))
    d.text((eg.W / 2, P(112)), conf["prompt"], font=prompt_font, fill=COL["navy"], anchor="mm")

    q_words = wr.parse(row["question"], plain=True)
    a_words = wr.parse(row["weak_answer"], plain=True)
    avail = P(494 - 140)
    img_h = P(int(conf.get("image_height", 96))) if row.get("_image") else 0
    for img_try in ([img_h, int(img_h * 0.75), 0] if img_h else [0]):
        gap = P(8)
        q_size, q_font, q_bold, q_lines = wr.fit(q_words, range(30 - (8 if img_try else 0), 17, -2), P(312 - 40), 3)
        q_lh = P(q_size * 1.22)
        q_h = P(14) + P(18) + P(6) + len(q_lines) * q_lh + P(16)
        a_size, a_font, a_bold, a_lines = wr.fit(a_words, range(28 - (8 if img_try else 0), 15, -2), P(312 - 44), 4)
        a_lh = P(a_size * 1.22)
        a_h = P(14) + P(24) + P(10) + len(a_lines) * a_lh + P(16)
        total = q_h + gap + a_h + ((img_try + gap) if img_try else 0)
        if total <= avail:
            break
    img_h = img_try if total <= avail else 0
    total = q_h + gap + a_h + ((img_h + gap) if img_h else 0)

    y = P(140) + max(0, (avail - total) // 2)
    anims = []
    if img_h:
        anims.append(eg.Anim(banner(row["_image"], P(312), img_h, P(3), COL["navy"]), P(24), y, delay=0.1))
        y += img_h + gap

    card = eg.rounded_sprite(P(312), q_h, P(22), COL["cream"], COL["navy"], P(3))
    cd = eg.ImageDraw.Draw(card)
    wr.left_spaced(cd, conf["question_label"], P(18), P(14) + P(9), eg.get_font("poppins", 800, P(13)),
                   0.14 * P(13), COL["navy"])
    for i, line in enumerate(q_lines):
        wr.draw_line(cd, line, P(156) - wr.line_width(line) / 2, P(14) + P(18) + P(6) + (i + 0.5) * q_lh,
                     q_font, q_bold, P(q_size), COL["navy"], None)
    anims.append(eg.Anim(card, P(24), y, delay=0.25))
    y += q_h + gap

    weak = eg.rounded_sprite(P(312), a_h, P(22), COL["cream"], R, P(3))
    wd = eg.ImageDraw.Draw(weak)
    wr.tag(wd, P(16), P(14), "x", conf["wrong_label"], R, (255, 255, 255))
    for i, line in enumerate(a_lines):
        wr.draw_line(wd, line, P(156) - wr.line_width(line) / 2, P(14) + P(24) + P(10) + (i + 0.5) * a_lh,
                     a_font, a_bold, P(a_size), COL["navy"], None)
    anims.append(eg.Anim(weak, P(24), y, delay=wr.PLAN.get("weak_delay", 1.2)))

    logo = eg.build_logo_layer(0.0)
    if logo:
        anims.append(logo)
    start = conf["countdown_start"]
    digits = eg.CONFIG["countdown"]["digits"]
    diameter = P(60)
    for i, digit in enumerate(digits):
        sprite = eg.circle_sprite(diameter, COL["navy"])
        eg.ImageDraw.Draw(sprite).text((diameter / 2, diameter / 2 + P(1)), str(digit),
                                       font=eg.get_font("poppins", 800, P(32)), fill=COL["yellow"], anchor="mm")
        last = i == len(digits) - 1
        anims.append(eg.Anim(sprite, eg.W / 2 - diameter / 2, P(506), delay=start + i,
                             until=None if last else start + i + 1, fade=(i == 0)))
    return eg.Scene(static, anims, conf["durations"][0])


def build_scenes(row, base):
    # the answer scene is the proven wrong-vs-correct layout: weak (struck through) -> strong -> why
    return [build_question_scene(row, base), wr.build_answer_scene(row["_wr"], base)]


def to_wr_row(row):
    return {"_line": row["_line"], "wrong_sentence": row["weak_answer"], "correct_sentence": row["strong_answer"],
            "explanation": row.get("tip", ""), "example": "",
            "wrong_audio": row.get("question_audio", ""), "correct_audio": row.get("answer_audio", "")}


def attach_tts(row, settings):
    """Create missing per-row interview speech using the shared Edge TTS cache."""
    for audio_field, text_field in (("question_audio", "question"), ("answer_audio", "strong_answer")):
        if row.get(audio_field):
            continue
        path = tts_helper.speak(row[text_field], settings)
        if path:
            row[audio_field] = path


def tts_voice_for_video(conf, settings):
    voice = copy.deepcopy(conf.get("voice") or {})
    if not settings.get("enabled", True):
        return voice
    files = voice.get("files", {})
    for key, phrase in VOICE_PHRASES.items():
        path = tts_helper.speak(phrase, settings)
        files[key] = path
    return voice


# ---------------------------------------------------------------- data + main

def parse_rows(text):
    import csv
    import io
    import re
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


def main():
    parser = argparse.ArgumentParser(description="Generate short-form interview-English videos.")
    parser.add_argument("--input", default=None, help="CSV file or Google Sheet CSV link (overrides config).")
    parser.add_argument("--output", default=os.path.join(PROJECT_ROOT, "Output", "Interview"))
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"))
    parser.add_argument("--fonts", default=None)
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--style-start", type=int, default=0)
    parser.add_argument("--gemini", action="store_true", help="Generate missing pictures from image_prompt (needs GEMINI_API_KEY).")
    parser.add_argument("--tts", action="store_true", help="Synthesize narration for each video with edge-tts.")
    args = parser.parse_args()
    if not os.path.isabs(args.output):
        args.output = os.path.abspath(os.path.join(PROJECT_ROOT, args.output))
    if not os.path.isabs(args.config):
        args.config = os.path.abspath(os.path.join(PROJECT_ROOT, args.config))

    config = eg.apply_script_overrides(eg.load_config(args.config), "interview")
    merged = eg.deep_merge(copy.deepcopy(IV_DEFAULTS), config.get("interview", {}))
    config["interview"] = merged
    config["wrongright"] = merged          # wr's helpers and the engine read the wrongright key
    if not (isinstance(merged["durations"], list) and len(merged["durations"]) == 2):
        merged["durations"] = list(IV_DEFAULTS["durations"])
    config["video"]["durations"] = merged["durations"]
    config["countdown"]["start_at"] = merged["countdown_start"]
    eg.configure(config)
    eg.FONT_DIRS.insert(0, args.fonts or os.path.join(PROJECT_ROOT, config["fonts_dir"]))

    tts_settings = None
    voice_conf = merged.get("voice", {})
    if args.tts and voice_conf.get("enabled", True):
        if tts_helper is None:
            eg.note_once("Note: --tts needs tts_helper.py and edge-tts. Run: python -m pip install edge-tts")
        else:
            tts_settings = tts_helper.settings(config, "interview")

    # data loading reuses the wrong-vs-correct loader (sheet link / cache / local csv)
    text, source = wr.load_csv_text(args, merged)
    rows = parse_rows(text)
    if not rows:
        raise SystemExit("The data has no rows.")
    if args.limit:
        rows = rows[: args.limit]
    print(f"Read {len(rows)} row(s) from {source}.")

    styles, mode = eg.get_styles(config, "interview")
    base_cache, last = {}, None
    os.makedirs(args.output, exist_ok=True)

    for i, row in enumerate(rows, 1):
        missing = [k for k in REQUIRED if not row.get(k)]
        if missing:
            raise SystemExit(f"Row {i}: missing value for {', '.join(missing)}")
        row["_index"] = i
        video_tts_settings = None
        if args.tts and tts_settings is not None:
            video_tts_settings = tts_helper.for_video(tts_settings)
            attach_tts(row, video_tts_settings)
        row["_wr"] = to_wr_row(row)
        if styles:
            idx = eg.pick_style_index(len(styles), i - 1 + args.style_start, mode, last)
            last = idx
            eg.configure(eg.build_style_config(config, styles[idx]))
            base = base_cache.setdefault(idx, office_base(eg.make_base(), eg.CONFIG["wrongright"]))
            print(f"Row {i}: style '{styles[idx].get('name', idx)}'")
        else:
            eg.configure(config)
            base = base_cache.setdefault(None, office_base(eg.make_base(), eg.CONFIG["wrongright"]))
        conf = eg.CONFIG["wrongright"]
        if video_tts_settings is not None:
            conf["voice"] = tts_voice_for_video(conf, video_tts_settings)

        row["_image"] = find_image(row, conf) if conf.get("image_height", 0) else None
        if args.gemini and not row["_image"] and row.get("image_prompt"):
            target = os.path.join(images_dir(conf), f"{i:03d}.png")
            print(f"Row {i}: asking Gemini for a picture...")
            if gemini_image(row["image_prompt"], target, conf):
                row["_image"] = target

        wr.plan_row(row["_wr"], conf)
        wr.PLAN["weak_delay"] = max(1.2, conf["countdown_start"] - 1.3)     # weak answer lands just before the countdown
        eg.CONFIG["video"]["durations"] = list(conf["durations"])
        eg.CONFIG["countdown"]["start_at"] = conf["countdown_start"]

        if args.preview:
            scenes = build_scenes(row, base)
            a = os.path.join(args.output, f"preview_{i:03d}_question.png")
            b = os.path.join(args.output, f"preview_{i:03d}_answer.png")
            scenes[0].render(conf["countdown_start"] + 0.5).save(a)
            scenes[1].render(4.0).save(b)
            print(f"Created: {a}\nCreated: {b}")
        else:
            path = os.path.join(args.output, f"interview_{i:03d}_{wr.slug(row['question'])}.mp4")
            eg.make_video(row, path, base, scenes_fn=build_scenes, audio_fn=wr.build_audio)
            print(f"Created: {path}")


if __name__ == "__main__":
    main()