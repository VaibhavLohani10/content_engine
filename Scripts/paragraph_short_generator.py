"""
Read-Aloud Paragraph Shorts Generator  ("Speak along")
Creates 9:16 (1080x1920) speaking-practice videos from every row of a CSV / Google Sheet:
a short personal paragraph (my school life, my trip to Goa, my best friend ...) appears on screen and the
words light up one by one, in time with the voice, like karaoke. Same look, fonts, styles, branding and
music engine as the other English videos - keep english_short_generator.py AND wrong_right_short_generator.py
in the same Scripts folder.

Flow of each video:
  1. Intro  (about 2.5 s)  - a hook line, the topic card, an optional picture, "NN words - NN sec"
  2. Pages  (as long as the voice) - the paragraph, the current word highlighted yellow, read words go dark.
                            A long paragraph is split into pages automatically.
  3. Outro  (about 4 s)    - "NOW YOUR TURN - read it aloud again!", the *power words* to remember, follow line

CSV / GOOGLE SHEET COLUMNS (first row = headers; use a new tab):
    title          e.g. My School Life
    text           the paragraph. Wrap useful words in *stars* = "power words"
                   (underlined in green, and listed at the end).
                   e.g. When I was a child, I *walked* to school with my best friend every morning.
    image          (optional) picture file name inside Input/Paragraph/Images/
    image_prompt   (optional) text for --gemini to make the picture (saved in the same folder)
    audio          (optional) voice file name; if empty, Audio/Voice/Paragraph/001.mp3 (row number) is used
    voice          (optional) edge-tts voice for --tts, e.g. en-IN-NeerjaNeural, en-US-AriaNeural

VOICE - three ways, use whichever you like:
  1. Your own edge-tts files: save each row's audio as  Audio/Voice/Paragraph/001.mp3, 002.mp3 ...
     (the row number, or any name written in the "audio" column).
  2. Let this script do it:  pip install edge-tts   then run with  --tts .  It creates the audio AND the exact
     word timings (001.json) for rows that need audio. Generated TTS is refreshed when its text, voice, or rate
     changes. Use --refresh-tts to force-refresh default row audio; explicit "audio" column files are preserved.
  3. No audio at all: the video still works as silent read-along practice (reading speed in config: "wpm").
  If a file has no word timings (001.json), the words are timed from the audio length and the word lengths -
  close, and good enough for a read-along.

Run:
    python paragraph_short_generator.py
    python paragraph_short_generator.py --tts --limit 2
    python paragraph_short_generator.py --preview            (PNG stills only, very fast)
    python paragraph_short_generator.py --input paragraph.csv --output videos_paragraph
"""
import argparse
import asyncio
import bisect
import copy
import csv
import hashlib
import io
import json
import os
import re
import sys
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
try:
    import english_short_generator as eg
    import Wrong_right_short_generator as wr
    import interview_short_generator as iv
    import tts_helper
except ImportError:
    raise SystemExit("english_short_generator.py, Wrong_right_short_generator.py and interview_short_generator.py "
                     "must be in the same folder as this script.")

PG_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": os.path.join(PROJECT_ROOT, "Input", "Paragraph", "paragraph.csv"),
    "cache_file": os.path.join(PROJECT_ROOT, "Testing", "paragraph_sheet_cache.csv"),
    "images_dir": "Input/Paragraph/Images",
    "title": "READ ALOUD",
    "hook": "Can you read this out loud?",
    "outro_title": "NOW YOUR TURN",
    "outro_text": "Read it aloud again!",
    "words_label": "WORDS TO REMEMBER",
    "follow_text": "Follow for daily speaking practice",
    "intro_seconds": 2.6,
    "outro_seconds": 4.0,
    "font_size": 23,                 # paragraph text size (shrinks / grows a little to fit)
    "wpm": 120,                      # reading speed when a row has no audio (words per minute)
    "image_height": 190,             # picture size on the intro card (0 = never show pictures)
    "countdown_start": 2.0,
    "tts_voice": "en-IN-NeerjaNeural",
    "tts_rate": "-5%",               # edge-tts speed, slower is clearer for practice
    "gain": 1.0,
    "music_duck": 0.3,
    "effects_scale": 0.6,
    "audio_folder": "Audio/Voice/Paragraph",
    "gemini": {"model": "gemini-2.5-flash-image",
               "style_hint": "flat colourful illustration, warm and friendly, no text, no letters"},
    "wrong_color": [214, 45, 60],
}

ALIASES = {
    "title": ("title", "topic", "heading"),
    "text": ("text", "paragraph", "essay", "passage"),
    "image": ("image", "picture", "img"),
    "image_prompt": ("image_prompt", "picture_prompt", "prompt"),
    "audio": ("audio", "voice_file", "audio_file"),
    "voice": ("voice", "tts_voice"),
}
REQUIRED = ["title", "text"]
SENTENCE_END = (".", "!", "?")


def cfg():
    return eg.CONFIG["paragraph"]


def mix(a, b, t):
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


# ---------------------------------------------------------------- voice: files, edge-tts, word timings

def audio_dir(conf):
    d = conf.get("audio_folder", "Audio/Voice/Paragraph")
    return d if os.path.isabs(d) else os.path.abspath(os.path.join(PROJECT_ROOT, d))


def find_audio(row, conf):
    folder = audio_dir(conf)
    name = row.get("audio") or f"{row['_index']:03d}"
    path = wr.find_voice_file(folder, name)
    if path is None and row.get("audio"):
        eg.note_once(f"Note: audio file '{row['audio']}' was not found in {folder} - using the reading-speed timing.")
    return path


def tts_make(text, out_path, voice, rate):
    """Create out_path (mp3) and out_path-with-.json (word timings in seconds) with edge-tts. True on success."""
    try:
        import edge_tts
    except ImportError:
        eg.note_once("Note: --tts needs edge-tts. Run:  python -m pip install edge-tts")
        return False
    clean = re.sub(r"\*", "", text)

    async def run():
        try:
            com = edge_tts.Communicate(clean, voice, rate=rate, boundary="WordBoundary")
        except TypeError:                       # older edge-tts versions only send word boundaries anyway
            com = edge_tts.Communicate(clean, voice, rate=rate)
        audio, marks = bytearray(), []
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                marks.append({"text": chunk["text"], "start": s, "end": s + chunk["duration"] / 1e7})
        return bytes(audio), marks

    try:
        audio, marks = asyncio.run(run())
    except Exception as exc:                    # network / voice name problems must not stop the batch
        print(f"Note: edge-tts failed ({exc}) - this row uses the reading-speed timing.")
        return False
    if not audio:
        print("Note: edge-tts returned no audio.")
        return False
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as handle:
        handle.write(audio)
    with open(os.path.splitext(out_path)[0] + ".json", "w", encoding="utf-8") as handle:
        json.dump(marks, handle)
    with open(tts_manifest_path(out_path), "w", encoding="utf-8") as handle:
        json.dump(tts_signature(text, voice, rate), handle)
    return True


def tts_manifest_path(out_path):
    return os.path.splitext(out_path)[0] + ".tts.json"


def tts_signature(text, voice, rate):
    clean_text = re.sub(r"\*", "", text)
    text_hash = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
    return {"text_sha256": text_hash, "voice": voice, "rate": rate}


def tts_cache_matches(out_path, text, voice, rate):
    manifest_path = tts_manifest_path(out_path)
    if not os.path.isfile(manifest_path):
        return None
    with open(manifest_path, encoding="utf-8") as handle:
        return json.load(handle) == tts_signature(text, voice, rate)


def speech_span(samples):
    """(first, last) second of real speech inside a clip, ignoring silence at both ends."""
    sr = eg.SAMPLE_RATE
    win = int(0.02 * sr)
    n = len(samples) // win
    if n < 2:
        return 0.0, len(samples) / sr
    rms = np.sqrt((samples[: n * win].reshape(n, win) ** 2).mean(axis=1))
    loud = np.where(rms > max(0.01, rms.max() * 0.08))[0]
    if len(loud) == 0:
        return 0.0, len(samples) / sr
    return max(0.0, loud[0] * 0.02 - 0.05), min(len(samples) / sr, (loud[-1] + 1) * 0.02 + 0.1)


def weights(words):
    """Relative time each word takes, with extra pause weight after commas and full stops."""
    out = []
    for w in words:
        t = w["t"]
        weight = len(re.sub(r"\W", "", t)) + 2.0
        if t.endswith(SENTENCE_END):
            weight += 5
        elif t.endswith((",", ";", ":")):
            weight += 2.5
        out.append(weight)
    return out


def word_times(words, span, marks):
    """[(start, end)] for every word, in seconds from the moment the speech starts."""
    n = len(words)
    if marks and len(marks) == n:                         # exact edge-tts timings
        t0 = marks[0]["start"]
        return [(m["start"] - t0, m["end"] - t0) for m in marks]
    if marks and len(marks) > 1:                          # different word count: stretch the real timings
        starts = np.interp(np.linspace(0, len(marks) - 1, n), np.arange(len(marks)), [m["start"] for m in marks])
        ends = np.interp(np.linspace(0, len(marks) - 1, n), np.arange(len(marks)), [m["end"] for m in marks])
        return [(s - starts[0], e - starts[0]) for s, e in zip(starts, ends)]
    w = np.array(weights(words))
    edges = np.concatenate([[0.0], np.cumsum(w)]) / w.sum() * span
    return [(edges[i], edges[i + 1] - 0.03) for i in range(n)]


# ---------------------------------------------------------------- pagination

def paginate(words, conf):
    """Split the paragraph into pages. Returns (pages, font_size). pages = [[line, ...], ...] (lines = word dicts)."""
    P = eg.P
    max_w = P(312 - 44)
    avail = P(356 - 40)
    base = int(conf.get("font_size", 23))
    best = None
    for size in range(min(base + 5, 32), 15, -1):
        font = eg.get_font("fredoka", 600, P(size))
        lines = eg.wrap_words(words, font, font, max_w)
        lh = P(size * 1.5)
        per = max(1, int(avail // lh))
        if len(lines) <= per:                       # fits on one page: use the largest size that does
            return [lines], size
        if size <= base and best is None:
            best = (size, lines, per)
    size, lines, per = best
    pages, i = [], 0
    while i < len(lines):
        take = min(per, len(lines) - i)
        if i + take < len(lines):                   # prefer to end a page after a full stop in its last lines
            for back in range(0, min(3, take - 1)):
                if lines[i + take - 1 - back][-1]["t"].endswith(SENTENCE_END):
                    take -= back
                    break
        pages.append(lines[i: i + take])
        i += take
    # avoid a tiny last page (one short line): pull a line from the page before it
    if len(pages) > 1 and len(pages[-1]) == 1 and len(pages[-2]) > 2:
        pages[-1].insert(0, pages[-2].pop())
    return pages, size


# ---------------------------------------------------------------- the word-by-word highlight layer

class Karaoke:
    """Draws the word that is being spoken (yellow box) and the words already read (dark), on top of a page."""

    def __init__(self, items, starts, ends):
        self.items = items                    # [(x, y, read_sprite, active_sprite)]
        self.starts, self.ends = starts, ends

    def draw(self, frame, t):
        k = bisect.bisect_right(self.starts, t) - 1
        for i, (x, y, read, active) in enumerate(self.items):
            if i > k:
                break
            speaking = i == k and t < self.ends[i] + 0.12
            eg.paste_sprite(frame, active if speaking else read, x, y)


def word_sprites(text, font, size, mark, colors):
    """(read sprite, active sprite) for one word. The active one has a yellow rounded box behind the text."""
    P = eg.P
    w = int(font.getlength(text)) + 2
    pad_x, pad_y = int(font.getlength(" ") * 0.35), int(size * 0.62)
    sw, sh = w + 2 * pad_x, 2 * pad_y
    out = []
    for active in (False, True):
        ss = 3
        big = eg.Image.new("RGBA", (sw * ss, sh * ss), (0, 0, 0, 0))
        bd = eg.ImageDraw.Draw(big)
        if active:
            bd.rounded_rectangle((0, 0, sw * ss - 1, sh * ss - 1), radius=int(size * 0.22 * ss), fill=colors["yellow"])
        spr = big.resize((sw, sh), eg.Image.LANCZOS)
        d = eg.ImageDraw.Draw(spr)
        d.text((pad_x, sh / 2), text, font=font, fill=colors["navy"], anchor="lm")
        if mark:
            th = max(3, int(size * 0.1))
            d.rectangle((pad_x, sh / 2 + size * 0.42, pad_x + w, sh / 2 + size * 0.42 + th), fill=colors["green"])
        out.append(spr)
    return out[0], out[1], pad_x, pad_y


# ---------------------------------------------------------------- scenes

def header(row, base, title_text, sub_text):
    P, COL = eg.P, eg.COL
    static = base.copy()
    d = eg.ImageDraw.Draw(static)
    wr.draw_title(d, title_text)
    sub_font = eg.fit_font("bebas", 400, P(26), sub_text, P(300))
    d.text((eg.W / 2, P(112)), sub_text, font=sub_font, fill=COL["navy"], anchor="mm")
    return static, d


def build_intro(row, base, info):
    P, COL = eg.P, eg.COL
    conf = cfg()
    static, d = header(row, base, conf["title"], conf["hook"])
    anims = []
    y = P(150)
    if row.get("_image"):
        h = P(int(conf.get("image_height", 190)))
        anims.append(eg.Anim(iv.banner(row["_image"], P(312), h, P(3), COL["navy"]), P(24), y, delay=0.1))
        y += h + P(12)
    # topic card
    words = wr.parse(row["title"], plain=True)
    size, font, fbold, lines = wr.fit(words, range(44, 23, -2), P(312 - 44), 3, weight=700, bold=700)
    lh = P(size * 1.2)
    card_h = P(26) + len(lines) * lh + P(26)
    card = eg.rounded_sprite(P(312), card_h, P(24), COL["navy"], COL["navy"], P(3))
    cd = eg.ImageDraw.Draw(card)
    for i, line in enumerate(lines):
        wr.draw_line(cd, line, P(156) - wr.line_width(line) / 2, P(26) + (i + 0.5) * lh, font, fbold, P(size),
                     COL["yellow"], None)
    if not row.get("_image"):
        y = P(150) + max(0, (P(330) - card_h) // 2)
    anims.append(eg.Anim(card, P(24), y, delay=0.3))
    y += card_h + P(12)
    chip = f"{info['words']} WORDS  -  ABOUT {info['seconds']} SECONDS"
    chip_font = eg.get_font("poppins", 800, P(14))
    cw = int(chip_font.getlength(chip)) + P(36)
    tag = eg.rounded_sprite(cw, P(30), P(15), COL["yellow"], COL["navy"], P(2))
    eg.ImageDraw.Draw(tag).text((cw / 2, P(15) + 1), chip, font=chip_font, fill=COL["navy"], anchor="mm")
    anims.append(eg.Anim(tag, (eg.W - cw) / 2, y, delay=0.6))
    logo = eg.build_logo_layer(0.0)
    if logo:
        anims.append(logo)
    return eg.Scene(static, anims, conf["intro_seconds"])


def build_page(row, base, page_lines, size, page_no, n_pages, scene_start, scene_len, times):
    """One page of the paragraph. `times` = [(abs_start, abs_end)] for the words on this page."""
    P, COL = eg.P, eg.COL
    conf = cfg()
    static, d = header(row, base, conf["title"], row["title"])
    card_h = P(356)
    card = eg.rounded_sprite(P(312), card_h, P(22), COL["cream"], COL["navy"], P(3))
    cd = eg.ImageDraw.Draw(card)
    muted = mix(COL["navy"], COL["cream"], 0.58)
    font = eg.get_font("fredoka", 600, P(size))
    lh = P(size * 1.5)
    top = (card_h - len(page_lines) * lh) / 2
    items, k = [], 0
    for li, line in enumerate(page_lines):
        cy = top + (li + 0.5) * lh
        for word in line:
            x = P(22) + word["x"]
            cd.text((x, cy), word["t"], font=font, fill=muted, anchor="lm")
            if word["mark"]:
                th = max(3, int(P(size) * 0.1))
                cd.rectangle((x, cy + P(size) * 0.42, x + word["w"], cy + P(size) * 0.42 + th),
                             fill=mix(COL["green"], COL["cream"], 0.45))
            read, active, px, py = word_sprites(word["t"], font, P(size), word["mark"], COL)
            items.append((P(24) + x - px, P(150) + cy - py, read, active))
            k += 1
    anims = [eg.Anim(card, P(24), P(150), delay=0.0)]
    if n_pages > 1:
        label = f"{page_no + 1} / {n_pages}"
        lf = eg.get_font("poppins", 800, P(13))
        tag = eg.rounded_sprite(int(lf.getlength(label)) + P(22), P(24), P(12), COL["navy"], COL["navy"], 0)
        eg.ImageDraw.Draw(tag).text((tag.width / 2, P(12) + 1), label, font=lf, fill=COL["yellow"], anchor="mm")
        anims.append(eg.Anim(tag, P(24) + P(312) - tag.width - P(12), P(150) + P(10), delay=0.15))
    anims.append(Karaoke(items, [s - scene_start for s, e in times], [e - scene_start for s, e in times]))
    logo = eg.build_logo_layer(scene_start)
    if logo:
        anims.append(logo)
    return eg.Scene(static, anims, scene_len)


def power_phrases(words):
    out, cur = [], []
    for w in words:
        if w["mark"]:
            cur.append(re.sub(r"^\W+|\W+$", "", w["t"]))
        elif cur:
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    seen, uniq = set(), []
    for p in out:
        if p and p.lower() not in seen:
            seen.add(p.lower())
            uniq.append(p)
    return uniq[:5]


def build_outro(row, base, scene_start, info):
    P, COL = eg.P, eg.COL
    conf = cfg()
    static, d = header(row, base, conf["outro_title"], conf["outro_text"])
    anims, y = [], P(150)
    phrases = info["power"]
    if phrases:
        lab_font = eg.get_font("poppins", 800, P(15))
        wr.left_spaced(d, conf["words_label"], P(36), y + P(10), lab_font, 0.14 * P(15), COL["navy"])
        y += P(30)
        for i, ph in enumerate(phrases):
            font = eg.fit_font("fredoka", 700, P(28), ph, P(312 - 60))
            h = P(52)
            chip = eg.rounded_sprite(P(312), h, P(18), COL["green"], COL["navy"], P(3))
            eg.ImageDraw.Draw(chip).text((P(156), h / 2), ph, font=font, fill=COL["white"], anchor="mm")
            anims.append(eg.Anim(chip, P(24), y, delay=0.25 + 0.3 * i))
            y += h + P(8)
    logo = eg.build_logo_layer(scene_start)
    if logo:
        anims.append(logo)
    follow, icons = eg.build_social_follow_block(eg.CONFIG.get("branding", {}), origin=(P(24), P(510)), delay=0.8)
    anims.append(eg.Anim(follow, P(24), P(510), delay=0.8))
    if icons:
        anims.append(icons)
    return eg.Scene(static, anims, conf["outro_seconds"])


# ---------------------------------------------------------------- planning one row

PLAN = {}


def plan_row(row, conf):
    """Words, pages, timings and audio for one row. Fills PLAN and returns the scene durations."""
    words = wr.parse(row["text"])
    pages, size = paginate(words, conf)
    flat = [w for p in pages for line in p for w in line]

    clip, span, marks = None, None, None
    if row.get("_audio"):
        samples = wr.decode_audio(row["_audio"])
        if samples is not None:
            s0, s1 = speech_span(samples)
            clip, span = (samples, s0), max(1.0, s1 - s0)
            side = os.path.splitext(row["_audio"])[0] + ".json"
            if os.path.isfile(side):
                try:
                    with open(side, encoding="utf-8") as handle:
                        marks = json.load(handle)
                except (OSError, ValueError):
                    marks = None
    if span is None:
        span = max(3.0, len(flat) * 60.0 / float(conf["wpm"]))
    rel = word_times(flat, span, marks if clip else None)

    intro = float(conf["intro_seconds"])
    onset = intro + 0.35                                   # speech starts a moment after the first page appears
    absolute = [(onset + s, onset + e) for s, e in rel]
    speech_end = absolute[-1][1]

    durations, page_times, k = [intro], [], 0
    starts = [intro]
    for p, lines in enumerate(pages):
        n = sum(len(line) for line in lines)
        page_times.append(absolute[k: k + n])
        k += n
        if p + 1 < len(pages):
            starts.append(max(starts[-1] + 1.0, absolute[k][0] - 0.25))
    for p in range(len(pages)):
        end = starts[p + 1] if p + 1 < len(pages) else speech_end + 0.7
        durations.append(round(end - starts[p], 3))
    durations.append(float(conf["outro_seconds"]))

    PLAN.clear()
    PLAN.update(pages=pages, size=size, times=page_times, starts=starts, durations=durations,
                clip=(onset - clip[1], clip[0] * float(conf.get("gain", 1.0))) if clip else None,
                words=len(flat), seconds=int(round(speech_end - onset)),
                power=power_phrases(words))
    return durations


def build_scenes(row, base):
    conf = cfg()
    info = {"words": PLAN["words"], "seconds": PLAN["seconds"], "power": PLAN["power"]}
    scenes = [build_intro(row, base, info)]
    n = len(PLAN["pages"])
    for p, lines in enumerate(PLAN["pages"]):
        scenes.append(build_page(row, base, lines, PLAN["size"], p, n, PLAN["starts"][p],
                                 PLAN["durations"][1 + p], PLAN["times"][p]))
    scenes.append(build_outro(row, base, sum(PLAN["durations"][:-1]), info))
    return scenes


# ---------------------------------------------------------------- audio

def build_audio(path):
    conf = cfg()
    sr = eg.SAMPLE_RATE
    total = sum(PLAN["durations"])
    buf = np.zeros(int((total + 0.5) * sr))
    vol = eg.CONFIG["audio"]["volume"]
    clip = PLAN["clip"]
    plan = {"on": bool(clip), "clips": [], "duck": float(conf.get("music_duck", 0.3))}
    if clip:
        plan["clips"] = [(max(0.0, clip[0]), clip[1])]
        vol *= float(conf.get("effects_scale", 0.6))
    eg.mix_music_ducked(buf, total, script_name="paragraph", plan=plan)
    eg.add_tone(buf, 0.15, 660, 0.12, vol * 0.25, decay=30)                       # intro pop
    for st in PLAN["starts"][1:]:                                                  # page turns
        eg.add_tone(buf, st, 880, 0.1, vol * 0.25, decay=30)
    out = sum(PLAN["durations"][:-1])
    eg.add_tone(buf, out + 0.1, 1046.5, 0.5, vol * 0.5, decay=6)                   # "your turn" chime
    eg.add_tone(buf, out + 0.2, 1568.0, 0.6, vol * 0.4, decay=6)
    if clip:
        start = max(0.0, clip[0])
        i = int(start * sr)
        samples = clip[1]
        end = min(len(buf), i + len(samples))
        buf[i:end] += samples[: end - i]
    peak = float(np.max(np.abs(buf)))
    if peak > 0.95:
        buf *= 0.95 / peak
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


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"\*", "", text).lower()).strip("-")[:40] or "paragraph"


def main():
    parser = argparse.ArgumentParser(description="Generate read-aloud paragraph practice videos.")
    parser.add_argument("--input", default=None, help="CSV file or Google Sheet CSV link (overrides config).")
    parser.add_argument("--output", default=os.path.join(PROJECT_ROOT, "Output", "Paragraph"))
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"))
    parser.add_argument("--fonts", default=None)
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--style-start", type=int, default=0)
    parser.add_argument("--tts", action="store_true", help="Create or refresh generated voice files with edge-tts.")
    parser.add_argument(
        "--refresh-tts",
        action="store_true",
        help="Force-refresh default row audio. Requires --tts; explicit audio-column files are preserved.",
    )
    parser.add_argument("--gemini", action="store_true", help="Generate missing pictures from image_prompt (needs GEMINI_API_KEY).")
    args = parser.parse_args()
    if args.refresh_tts and not args.tts:
        parser.error("--refresh-tts requires --tts")
    if not os.path.isabs(args.output):
        args.output = os.path.abspath(os.path.join(PROJECT_ROOT, args.output))
    if not os.path.isabs(args.config):
        args.config = os.path.abspath(os.path.join(PROJECT_ROOT, args.config))

    config = eg.apply_script_overrides(eg.load_config(args.config), "paragraph")
    merged = eg.deep_merge(copy.deepcopy(PG_DEFAULTS), config.get("paragraph", {}))
    config["paragraph"] = merged
    config["wrongright"] = merged                       # lets the shared wrong-vs-correct helpers (loader, red) work
    config["video"]["durations"] = [merged["intro_seconds"], 6.0, merged["outro_seconds"]]
    config["countdown"]["start_at"] = merged["countdown_start"]
    eg.configure(config)
    eg.FONT_DIRS.insert(0, args.fonts or os.path.join(PROJECT_ROOT, config["fonts_dir"]))

    text, source = wr.load_csv_text(args, merged)
    rows = parse_rows(text)
    if not rows:
        raise SystemExit("The data has no rows.")
    if args.limit:
        rows = rows[: args.limit]
    print(f"Read {len(rows)} row(s) from {source}.")

    styles, mode = eg.get_styles(config, "paragraph")
    base_cache, last = {}, None
    os.makedirs(args.output, exist_ok=True)

    for i, row in enumerate(rows, 1):
        missing = [k for k in REQUIRED if not row.get(k)]
        if missing:
            raise SystemExit(f"Row {i}: missing value for {', '.join(missing)}")
        row["_index"] = i
        if styles:
            idx = eg.pick_style_index(len(styles), i - 1 + args.style_start, mode, last)
            last = idx
            eg.configure(eg.build_style_config(config, styles[idx]))
            base = base_cache.setdefault(idx, eg.make_base())
            print(f"Row {i}: style '{styles[idx].get('name', idx)}'")
        else:
            eg.configure(config)
            base = base_cache.setdefault(None, eg.make_base())
        conf = eg.CONFIG["paragraph"]

        row["_image"] = iv.find_image({"image": row["image"], "_index": i}, dict(conf)) if conf.get("image_height", 0) else None
        if args.gemini and not row["_image"] and row.get("image_prompt"):
            target = os.path.join(iv.images_dir(conf), f"{i:03d}.png")
            print(f"Row {i}: asking Gemini for a picture...")
            if iv.gemini_image(row["image_prompt"], target, conf):
                row["_image"] = target

        row["_audio"] = find_audio(row, conf)
        explicit_audio_exists = bool(row.get("audio") and row["_audio"])
        if args.tts and not explicit_audio_exists:
            out_mp3 = os.path.join(audio_dir(conf), f"{i:03d}.mp3")
            video_tts_settings = tts_helper.for_video(tts_helper.settings(config, "paragraph"))
            voice = row.get("voice") or video_tts_settings["voice_en"] or conf["tts_voice"]
            cache_matches = tts_cache_matches(out_mp3, row["text"], voice, conf["tts_rate"])
            refresh = args.refresh_tts or not row["_audio"] or cache_matches is False
            if refresh:
                print(f"Row {i}: making the voice with edge-tts...")
                if tts_make(row["text"], out_mp3, voice, conf["tts_rate"]):
                    row["_audio"] = out_mp3
                elif args.refresh_tts or cache_matches is False:
                    raise SystemExit(f"Row {i}: TTS refresh failed; refusing to reuse stale audio.")
            elif cache_matches is None:
                print(
                    f"Row {i}: preserving existing audio without TTS metadata; "
                    "use --refresh-tts to replace it."
                )

        durations = plan_row(row, conf)
        eg.CONFIG["video"]["durations"] = list(durations)

        if args.preview:
            scenes = build_scenes(row, base)
            mid = scenes[1]
            stills = [("intro", scenes[0], 1.5), ("page", mid, mid.duration * 0.45), ("outro", scenes[-1], 2.0)]
            for name, scene, t in stills:
                p = os.path.join(args.output, f"preview_{i:03d}_{name}.png")
                scene.render(t).save(p)
                print(f"Created: {p}")
        else:
            path = os.path.join(args.output, f"paragraph_{i:03d}_{slug(row['title'])}.mp4")
            eg.make_video(row, path, base, scenes_fn=build_scenes, audio_fn=build_audio)
            print(f"Created: {path}")


if __name__ == "__main__":
    main()