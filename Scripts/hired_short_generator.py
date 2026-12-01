"""
HIRED or REJECTED? Shorts Generator
Creates 9:16 (1080x1920) interview videos where TWO candidates answer the same question and the viewer
has to guess who gets the job. A "chat" look instead of the usual cards, typing dots, and big stamps that
slam down at the end. The vote ("Comment A or B") is what makes people comment.

Same fonts, branding, styles, background and music engine as the other English videos - keep
english_short_generator.py, wrong_right_short_generator.py and interview_short_generator.py in the same
Scripts folder (this script borrows the office wallpaper from the interview script).

Flow of each video (about 17 seconds):
  1. Question - the interviewer's question, typing dots, ANSWER A, typing dots, ANSWER B,
                "Who gets the job? Comment A or B", a 3-2-1 countdown with a drumroll
  2. Verdict  - the HIRED stamp slams onto the winner, the REJECTED stamp onto the other one,
                then a "WHY A WON" card and the follow line

CSV / GOOGLE SHEET COLUMNS (first row = headers; use a new tab):
    question      e.g. Why should we hire you?
    answer_a      e.g. Because I really need this job.
    answer_b      e.g. Because I cut my last team's report time by *30%*.
    winner        A or B   (mix them - do not always put the winner in A)
    reason        e.g. Numbers prove your value. B shows a result, not a need.
    weak_point    (optional) a short note under the loser, e.g. "Talks about needs, not value"
  Wrap the useful words in *stars*: they are plain on the question screen and highlighted yellow on the verdict.

VOICE (optional, same system as the other scripts) - put recordings in  Audio/Voice/Hired/ :
    interviewer_asks    "The interviewer asks..."
    who_gets_the_job    "Who gets the job? Comment A or B!"
    and_the_winner      "And the winner is..."
    why_it_won          "Here's why..."
    outro               "Follow for more interview tips!"
  A missing file is simply skipped. When a voice plays, the music dips and the sound effects get quieter.

LOOK (all optional, in the "hired" block of config.json):
    head_font     "bebas" (default) | "poppins" | "fredoka"   - labels, stamps, vote pill, countdown digits
    stamp_size    size of the HIRED / REJECTED stamps in units (default 18)
    a_color / b_color / hired_color / rejected_color   [r, g, b]
    fx            {"shadow": true, "impact": true, "confetti": true, "ring": true, "throb": true}
                  switch any effect off by setting it to false

Run:
    python hired_short_generator.py
    python hired_short_generator.py --input hired.csv --output videos_hired
    python hired_short_generator.py --preview        (PNG stills only, very fast)
    python hired_short_generator.py --limit 3
    python hired_short_generator.py --tts --limit 2
"""
import argparse
import copy
import csv
import io
import math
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
    import Wrong_right_short_generator as wr
    import interview_short_generator as iv
except ImportError:
    raise SystemExit("english_short_generator.py, Wrong_right_short_generator.py and interview_short_generator.py "
                     "must be in the same folder as this script.")
try:
    import tts_helper
except ImportError:
    tts_helper = None

HR_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": os.path.join(PROJECT_ROOT, "Input", "Hired", "hired.csv"),
    "cache_file": os.path.join(PROJECT_ROOT, "Testing", "hired_sheet_cache.csv"),
    "durations": [9.0, 9.5],             # [question scene, verdict scene] in seconds
    "countdown_start": 6.0,              # seconds into the first scene when "3" appears
    "title": "HIRED OR REJECTED?",
    "prompt": "Same question. Two answers.",
    "vote_text": "Who gets the job?  Comment A or B",
    "verdict_title": "THE VERDICT",
    "hired_text": "HIRED",
    "rejected_text": "REJECTED",
    "why_label": "WHY {w} WON",
    "follow_text": "Follow for a new interview tip",
    "a_color": [29, 78, 216],            # candidate A (deeper blue - better contrast on the pale card)
    "b_color": [194, 65, 12],            # candidate B (deeper orange)
    "hired_color": [21, 128, 61],
    "rejected_color": [220, 38, 38],
    "head_font": "bebas",                # bebas | poppins | fredoka
    "stamp_size": 18,                    # HIRED / REJECTED stamp size (units)
    "fx": {"shadow": True, "impact": True, "confetti": True, "ring": True, "throb": True},
    "image_height": 0,
    "office_decor": copy.deepcopy(iv.IV_DEFAULTS["office_decor"]),
    "style_mode": "cycle",
    "styles": copy.deepcopy(iv.IV_DEFAULTS["styles"]),
    "voice": {
        "enabled": True,
        "folder": "Audio/Voice/Hired",
        "gain": 1.0,
        "effects_scale": 0.5,
        "music_duck": 0.45,
        "tts_phrases": {
            "interviewer_asks": "The interviewer asks...",
            "who_gets_the_job": "Who gets the job? Comment A or B!",
            "and_the_winner": "And the winner is...",
            "why_it_won": "Here's why...",
            "outro": "Follow for more interview tips!",
        },
        "clips": [                        # scene: "question" or "verdict"; at = seconds from scene start (negative = from its end)
            {"file": "interviewer_asks", "scene": "question", "at": 0.25},
            {"file": "who_gets_the_job", "scene": "question", "at": 4.6},
            {"file": "and_the_winner", "scene": "verdict", "at": 0.1},
            {"file": "why_it_won", "scene": "verdict", "at": 3.4},
            {"file": "outro", "scene": "verdict", "at": -3.0},
        ],
    },
}

ALIASES = {
    "question": ("question", "interview_question", "q"),
    "answer_a": ("answer_a", "a", "candidate_a"),
    "answer_b": ("answer_b", "b", "candidate_b"),
    "winner": ("winner", "hired", "correct"),
    "reason": ("reason", "why", "explanation", "tip"),
    "weak_point": ("weak_point", "weakness", "loser_note"),
}
REQUIRED = ["question", "answer_a", "answer_b", "winner", "reason"]


def cfg():
    return eg.CONFIG["hired"]


def tts_voice_for_video(config, hired_conf, settings, row=None):
    voice = hired_conf.get("voice") or {}
    voice = copy.deepcopy(voice)
    if not settings.get("enabled", True):
        return voice
    phrases = voice.get("tts_phrases", {})
    folder = voice.get("folder", "Audio/Voice/Hired")
    if not os.path.isabs(folder):
        folder = os.path.abspath(os.path.join(PROJECT_ROOT, folder))

    def clip_duration(path):
        data = decode_audio(path) if path else None
        return len(data) / eg.SAMPLE_RATE if data is not None else 0.0

    def clip_spec(name):
        return next((clip for clip in voice.get("clips", [])
                     if os.path.splitext(os.path.basename(str(clip.get("file", ""))))[0] == name), None)

    def speak(text):
        path = tts_helper.speak(text, settings) if text else None
        return path, clip_duration(path)

    def schedule_fixed(name, text, scene, start):
        spec = clip_spec(name)
        if spec is None:
            return start
        path, duration = speak(text)
        if path:
            spec["file"] = path
        else:
            duration = clip_duration(find_voice_file(folder, str(spec.get("file", ""))))
        spec["scene"] = scene
        spec["at"] = start
        spec.pop("end_at", None)
        return start + duration

    def schedule_row(text, scene, start):
        path, duration = speak(text)
        if path:
            voice.setdefault("clips", []).append({"file": path, "scene": scene, "at": start})
        return start + duration

    if row is None:
        for clip in voice.get("clips", []):
            name = os.path.splitext(os.path.basename(str(clip.get("file", ""))))[0]
            if name in phrases:
                path = tts_helper.speak(phrases[name], settings)
                if path:
                    clip["file"] = path
        return voice

    # Keep configured cue lines, but schedule them around the spoken sheet content.
    question_cue_end = schedule_fixed("interviewer_asks", phrases.get("interviewer_asks", ""),
                                      "question", 0.25)
    question_start = question_cue_end + 0.1
    question_end = schedule_row((row or {}).get("question", ""), "question", question_start)
    candidate_a_show = max(2.5, question_end + 0.1)
    answer_a_end = schedule_row(
        "Candidate A says: " + (row or {}).get("answer_a", ""),
        "question", candidate_a_show + 0.1,
    )
    candidate_b_show = max(3.9, answer_a_end + 0.1)
    answer_b_end = schedule_row(
        "Candidate B says: " + (row or {}).get("answer_b", ""),
        "question", candidate_b_show + 0.1,
    )
    vote_start = answer_b_end + 0.15
    vote_end = schedule_fixed("who_gets_the_job", phrases.get("who_gets_the_job", ""),
                              "question", vote_start)
    digits = len(eg.CONFIG["countdown"]["digits"])
    countdown_start = max(float(hired_conf["countdown_start"]), vote_end + 0.2)
    question_length = max(float(hired_conf["durations"][0]), countdown_start + digits + 0.5,
                          vote_end + 0.5)

    verdict_cue_end = schedule_fixed("and_the_winner", phrases.get("and_the_winner", ""),
                                     "verdict", 0.1)
    winner = (row or {}).get("winner", "")
    winner_start = verdict_cue_end + 0.1
    winner_end = schedule_row(f"Candidate {winner} gets the job.", "verdict", winner_start)
    why_intro_start = winner_end + 0.1
    why_intro_end = schedule_fixed("why_it_won", phrases.get("why_it_won", ""),
                                   "verdict", why_intro_start)
    reason_start = why_intro_end + 0.1
    reason_end = schedule_row((row or {}).get("reason", ""), "verdict", reason_start)
    weak_point = (row or {}).get("weak_point", "").strip()
    weak_end = schedule_row("Avoid this: " + weak_point, "verdict", reason_end + 0.1) if weak_point else reason_end
    outro_start = weak_end + 0.2
    outro_end = schedule_fixed("outro", phrases.get("outro", ""), "verdict", outro_start)

    hired_conf["countdown_start"] = round(countdown_start, 2)
    hired_conf["durations"] = [
        round(question_length, 2),
        round(max(float(hired_conf["durations"][1]), outro_end + 1.25), 2),
    ]
    hired_conf["_timings"] = {
        "question": {
            "candidate_a_dots": max(0.0, candidate_a_show - 0.5),
            "candidate_a_show": candidate_a_show,
            "candidate_b_dots": max(0.0, candidate_b_show - 0.5),
            "candidate_b_show": candidate_b_show,
            "vote": vote_start,
        },
        "verdict": {
            "winner_stamp": max(1.6, winner_start + 0.25),
            "loser_stamp": max(2.5, max(1.6, winner_start + 0.25) + 0.7),
            "why": reason_start,
            "follow": outro_start,
        },
    }
    return voice


def col(name):
    return tuple(int(v) for v in cfg()[name])


def mix(a, b, t):
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def ease_out_back(p):
    c1 = 1.9
    return 1 + (c1 + 1) * (p - 1) ** 3 + c1 * (p - 1) ** 2


def fx(name):
    """True when the visual effect `name` is switched on (all are on by default)."""
    return bool((cfg().get("fx") or {}).get(name, True))


def head_spec_px(px):
    """(font name, weight, pixel size) of the heading font. Bebas runs small, so it is scaled up."""
    name = str(cfg().get("head_font", "bebas")).lower()
    if name == "bebas":
        return "bebas", 400, int(px * 1.3)
    return name, (600 if name == "fredoka" else 800), int(px)


def head_spec(units):
    return head_spec_px(eg.P(units))


def head_font(units):
    return eg.get_font(*head_spec(units))


def shadowed(sprite, color, dx=None, dy=None):
    """Sprite with a hard offset shadow to the bottom right. The sprite's top-left stays where it was."""
    if not fx("shadow"):
        return sprite
    dx = int(eg.P(3)) if dx is None else int(dx)
    dy = dx if dy is None else int(dy)
    sp = sprite.convert("RGBA")
    out = eg.Image.new("RGBA", (sp.width + dx, sp.height + dy), (0, 0, 0, 0))
    sil = eg.Image.new("RGBA", sp.size, tuple(int(c) for c in color)[:3] + (255,))
    out.paste(sil, (dx, dy), sp.split()[3])
    out.alpha_composite(sp, (0, 0))
    return out


# ---------------------------------------------------------------- animated layers

class TypingDots:
    """Three bouncing dots in a small bubble, shown from `start` until `end`."""

    def __init__(self, sprite, x, y, start, end):
        self.sprite, self.x, self.y, self.start, self.end = sprite, x, y, start, end

    def draw(self, frame, t):
        if t < self.start or t >= self.end:
            return
        d = eg.ImageDraw.Draw(frame)
        P = eg.P
        sprite = self.sprite
        eg.paste_sprite(frame, sprite, self.x, self.y)
        cx, cy = self.x + sprite.width / 2, self.y + sprite.height / 2
        for i in range(3):
            phase = (t - self.start) * 7.0 - i * 0.9
            lift = max(0.0, math.sin(phase)) * P(5)
            r = P(3.4)
            x = cx + (i - 1) * P(11)
            d.ellipse((x - r, cy - lift - r, x + r, cy - lift + r), fill=(120, 126, 140))


class Stamp:
    """A rotated stamp that slams down: starts big and transparent, lands with a small bounce."""

    def __init__(self, sprite, cx, cy, delay, duration=0.22):
        self.sprite, self.cx, self.cy, self.delay, self.duration = sprite, cx, cy, delay, duration

    def draw(self, frame, t):
        local = t - self.delay
        if local < 0:
            return
        p = min(1.0, local / self.duration)
        scale = 1.0 + (1.0 - ease_out_back(p)) * 1.1 if p < 1.0 else 1.0
        if p >= 1.0 and local < self.duration + 0.18:                    # tiny settle wobble
            scale = 1.0 + 0.04 * math.sin((local - self.duration) / 0.18 * math.pi)
        sprite = self.sprite
        if abs(scale - 1.0) > 0.005:
            w, h = max(1, int(sprite.width * scale)), max(1, int(sprite.height * scale))
            sprite = sprite.resize((w, h), eg.Image.BILINEAR)
        opacity = min(1.0, local / 0.08)
        eg.paste_sprite(frame, sprite, self.cx - sprite.width / 2, self.cy - sprite.height / 2, opacity)


class Pulse:
    """A soft coloured outline around a card that pulses once the verdict is in."""

    def __init__(self, x, y, w, h, color, delay):
        self.box, self.color, self.delay = (x, y, w, h), color, delay

    def draw(self, frame, t):
        local = t - self.delay
        if local < 0 or local > 0.9:
            return
        P = eg.P
        grow = P(14) * (local / 0.9)
        alpha = int(200 * (1 - local / 0.9))
        x, y, w, h = self.box
        layer = eg.Image.new("RGBA", frame.size, (0, 0, 0, 0))
        eg.ImageDraw.Draw(layer).rounded_rectangle((x - grow, y - grow, x + w + grow, y + h + grow),
                                                   radius=P(24) + grow, outline=self.color + (alpha,), width=P(4))
        frame.paste(layer, (0, 0), layer)


class Throb:
    """A sprite that pops in, then breathes gently so the call to action stays alive."""

    def __init__(self, sprite, cx, cy, delay):
        self.sprite, self.cx, self.cy, self.delay = sprite, cx, cy, delay

    def draw(self, frame, t):
        local = t - self.delay
        if local < 0:
            return
        if local < 0.3:
            k = 0.6 + 0.4 * ease_out_back(local / 0.3)
            opacity = min(1.0, local / 0.1)
        else:
            k = 1.0 + 0.05 * math.sin((local - 0.3) * 6.0)
            opacity = 1.0
        sp = self.sprite
        w, h = max(1, int(sp.width * k)), max(1, int(sp.height * k))
        if (w, h) != sp.size:
            sp = sp.resize((w, h), eg.Image.BILINEAR)
        eg.paste_sprite(frame, sp, self.cx - w / 2, self.cy - h / 2, opacity)


class RingTimer:
    """A ring that drains over one second (drawn inside the countdown circle)."""

    def __init__(self, cx, cy, radius, start, color, width):
        self.cx, self.cy, self.radius, self.start = cx, cy, radius, start
        self.color, self.width = tuple(color), width

    def draw(self, frame, t):
        local = t - self.start
        if local < 0 or local >= 1.0:
            return
        ss = 3
        size = int(2 * self.radius + 2 * self.width + 4)
        big = eg.Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
        c = size * ss / 2
        r = self.radius * ss
        eg.ImageDraw.Draw(big).arc((c - r, c - r, c + r, c + r), -90, -90 + 360.0 * (1.0 - local),
                                   fill=self.color + (255,), width=max(1, int(self.width * ss)))
        small = big.resize((size, size), eg.Image.LANCZOS)
        eg.paste_sprite(frame, small, self.cx - size / 2, self.cy - size / 2)


class Impact:
    """Short screen shake plus a white flash, for the moment a stamp lands."""

    def __init__(self, delay, strength=5, flash=0.4):
        self.delay, self.strength, self.flash = delay, strength, flash

    def draw(self, frame, t):
        local = t - self.delay
        dur = 0.28
        if local < 0 or local > dur:
            return
        k = 1.0 - local / dur
        s = int(round(eg.P(self.strength) * math.sin(local * 70) * k))
        if s:
            frame.paste(frame.copy(), (s, s))
        a = int(255 * self.flash * k * k)
        if a > 0:
            white = eg.Image.new(frame.mode, frame.size, (255,) * len(frame.getbands()))
            frame.paste(white, (0, 0), eg.Image.new("L", frame.size, a))


class Confetti:
    """A burst of paper pieces that fly up from (cx, cy), flutter and fall. Same burst every time."""

    def __init__(self, cx, cy, delay, colors, n=64, seed=7):
        P = eg.P
        rnd = random.Random(seed)
        self.cx, self.cy, self.delay, self.g = cx, cy, delay, P(600)
        self.parts = []
        for _ in range(n):
            ang = rnd.uniform(math.pi * 1.1, math.pi * 1.9)
            spd = P(rnd.uniform(140, 330))
            self.parts.append((math.cos(ang) * spd * 1.1, math.sin(ang) * spd, rnd.uniform(0, 6.28),
                               rnd.uniform(-9, 9), rnd.choice(colors), P(rnd.uniform(3, 5.5)),
                               rnd.uniform(1.2, 1.9)))

    def draw(self, frame, t):
        local = t - self.delay
        if local < 0:
            return
        d = eg.ImageDraw.Draw(frame)
        for vx, vy, ph, spin, color, size, life in self.parts:
            if local > life:
                continue
            x = self.cx + vx * local
            y = self.cy + vy * local + 0.5 * self.g * local * local
            a = ph + spin * local
            w = size * 0.5 * (0.35 + 0.65 * abs(math.cos(a * 0.7)))
            h = size * 0.85
            ca, sa = math.cos(a), math.sin(a)
            pts = [(x + px * ca - py * sa, y + px * sa + py * ca) for px, py in ((-w, -h), (w, -h), (w, h), (-w, h))]
            d.polygon(pts, fill=tuple(int(c) for c in color))


# ---------------------------------------------------------------- drawing pieces

def avatar(kind, color, d_px):
    """Round avatar: a person icon for the interviewer, a big letter for the candidates."""
    P = eg.P
    ss = 3
    big = eg.Image.new("RGBA", (d_px * ss, d_px * ss), (0, 0, 0, 0))
    bd = eg.ImageDraw.Draw(big)
    bd.ellipse((0, 0, d_px * ss - 1, d_px * ss - 1), fill=color)
    out = big.resize((d_px, d_px), eg.Image.LANCZOS)
    d = eg.ImageDraw.Draw(out)
    c = d_px / 2
    if kind == "hr":
        d.ellipse((c - d_px * 0.17, d_px * 0.2, c + d_px * 0.17, d_px * 0.54), fill=(255, 255, 255))
        d.pieslice((c - d_px * 0.32, d_px * 0.55, c + d_px * 0.32, d_px * 1.12), 180, 360, fill=(255, 255, 255))
        d.polygon([(c, d_px * 0.58), (c - d_px * 0.06, d_px * 0.68), (c, d_px * 0.86), (c + d_px * 0.06, d_px * 0.68)],
                  fill=color)                                           # tie
    else:
        d.text((c, c + 1), kind, font=eg.get_font(*head_spec_px(d_px * 0.52)), fill=(255, 255, 255), anchor="mm")
    return out


def bubble(w_px, h_px, fill, outline, radius, tail_side=None, tail_color=None):
    """Chat bubble sprite; a small tail on the left or right bottom corner."""
    P = eg.P
    sp = eg.rounded_sprite(w_px, h_px, radius, fill, outline, P(3))
    return sp


def layout(words, sizes, max_w, max_lines, weight=600, bold=700):
    return wr.fit(words, sizes, max_w, max_lines, weight=weight, bold=bold)


def text_block(sprite, lines, x_center, y_top, size, font, fbold, line_h, color, marked):
    for i, line in enumerate(lines):
        wr.draw_line(eg.ImageDraw.Draw(sprite), line, x_center - wr.line_width(line) / 2, y_top + (i + 0.5) * line_h,
                     font, fbold, size, color, "box" if marked else None, eg.COL["yellow"], eg.COL["navy"])


def stamp_sprite(text, color):
    """Rotated, double-bordered rubber stamp."""
    P = eg.P
    units = float(cfg().get("stamp_size", 18))
    if str(cfg().get("head_font", "bebas")).lower() != "bebas":
        units *= 0.75
    font = head_font(units)
    tw = int(font.getlength(text)) + P(24)
    th = int(P(units * 1.75))
    ss = 3
    big = eg.Image.new("RGBA", (tw * ss, th * ss), (0, 0, 0, 0))
    bd = eg.ImageDraw.Draw(big)
    bd.rounded_rectangle((0, 0, tw * ss - 1, th * ss - 1), radius=P(8) * ss, outline=color + (255,), width=P(3) * ss)
    bd.rounded_rectangle((P(5) * ss, P(5) * ss, tw * ss - 1 - P(5) * ss, th * ss - 1 - P(5) * ss), radius=P(5) * ss,
                         outline=color + (255,), width=P(1.2) * ss)
    big = big.resize((tw, th), eg.Image.LANCZOS)
    eg.ImageDraw.Draw(big).text((tw / 2, th / 2 + P(1)), text, font=font, fill=color + (255,), anchor="mm")
    base = eg.Image.new("RGBA", (tw, th), (255, 255, 255, 0))
    plate = eg.rounded_sprite(tw, th, P(8), (255, 255, 255, 235))
    base.alpha_composite(plate)
    base.alpha_composite(big)
    return base.rotate(9, expand=True, resample=eg.Image.BICUBIC)


# ---------------------------------------------------------------- shared geometry

LEFT = 24            # units
AV = 38              # avatar diameter, units
BUB_X = 72           # bubble left edge, units
BUB_W = 312 - (BUB_X - LEFT)  # bubble width, units (264)


def fit_answer(words, sizes_hi, max_lines=4):
    P = eg.P
    return layout(words, range(sizes_hi, 13, -2), P(BUB_W - 32), max_lines)


# ---------------------------------------------------------------- scene 1: question + two answers

def build_question_scene(row, base):
    P, COL = eg.P, eg.COL
    conf = cfg()
    timing = (conf.get("_timings") or {}).get("question", {})
    static = base.copy()
    d = eg.ImageDraw.Draw(static)
    wr.draw_title(d, conf["title"])
    pf = eg.fit_font("bebas", 400, P(26), conf["prompt"], P(300))
    d.text((eg.W / 2, P(112)), conf["prompt"], font=pf, fill=COL["navy"], anchor="mm")

    A, B = col("a_color"), col("b_color")
    q_w = wr.parse(row["question"], plain=True)
    a_w = wr.parse(row["answer_a"], plain=True)
    b_w = wr.parse(row["answer_b"], plain=True)
    gap = P(8)
    avail = P(436 - 140)

    for step in range(0, 10):
        k = 1.0 - 0.06 * step
        qs, qf, qb, ql = layout(q_w, range(round(30 * k), 13, -2), P(BUB_W - 32), 3)
        as_, af, ab, al = fit_answer(a_w, round(28 * k))
        bs, bf, bb, bl = fit_answer(b_w, round(28 * k))
        qh = P(14) + len(ql) * P(qs * 1.22) + P(14)
        ah = P(26) + len(al) * P(as_ * 1.22) + P(12)
        bh = P(26) + len(bl) * P(bs * 1.22) + P(12)
        if qh + ah + bh + 2 * gap <= avail:
            break
    top = P(140) + max(0, (avail - (qh + ah + bh + 2 * gap)) // 3)
    anims = []

    # interviewer bubble (left)
    qb_sp = eg.rounded_sprite(P(BUB_W), qh, P(18), COL["white"], COL["navy"], P(3))
    qd = eg.ImageDraw.Draw(qb_sp)
    for i, line in enumerate(ql):
        wr.draw_line(qd, line, P(BUB_W) / 2 - wr.line_width(line) / 2, P(14) + (i + 0.5) * P(qs * 1.22), qf, qb, P(qs),
                     COL["navy"], None)
    anims.append(eg.Anim(avatar("hr", COL["navy"], P(AV)), P(LEFT), top, delay=0.15))
    anims.append(eg.Anim(shadowed(qb_sp, COL["navy"]), P(BUB_X), top, delay=0.3))
    y = top + qh + gap

    def candidate(y, h, lines, size, font, fbold, color, label, t_dots, t_show):
        sp = eg.rounded_sprite(P(BUB_W), h, P(18), mix(color, (255, 255, 255), 0.88), color, P(3))
        sd = eg.ImageDraw.Draw(sp)
        lf = head_font(12)
        wr.left_spaced(sd, f"CANDIDATE {label}", P(14), P(14), lf, 0.12 * P(12), color)
        for i, line in enumerate(lines):
            wr.draw_line(sd, line, P(BUB_W) / 2 - wr.line_width(line) / 2, P(26) + (i + 0.5) * P(size * 1.22),
                         font, fbold, P(size), COL["navy"], None)
        dots = eg.rounded_sprite(P(60), P(32), P(16), COL["white"], color, P(2))
        out = [eg.Anim(avatar(label, color, P(AV)), P(LEFT), y, delay=t_dots),
               TypingDots(dots, P(BUB_X), y, t_dots, t_show),
               eg.Anim(shadowed(sp, COL["navy"]), P(BUB_X), y, delay=t_show)]
        return out

    a_dots = float(timing.get("candidate_a_dots", 1.5))
    a_show = float(timing.get("candidate_a_show", 2.5))
    b_dots = float(timing.get("candidate_b_dots", 2.9))
    b_show = float(timing.get("candidate_b_show", 3.9))
    anims += candidate(y, ah, al, as_, af, ab, A, "A", a_dots, a_show)
    y += ah + gap
    anims += candidate(y, bh, bl, bs, bf, bb, B, "B", b_dots, b_show)
    y += bh

    # vote pill
    hn, hwt, hsz = head_spec(17)
    vf = eg.fit_font(hn, hwt, hsz, conf["vote_text"], P(300))
    vw = int(vf.getlength(conf["vote_text"])) + P(34)
    pill = eg.rounded_sprite(vw, P(34), P(17), COL["yellow"], COL["navy"], P(2))
    eg.ImageDraw.Draw(pill).text((vw / 2, P(17) + 1), conf["vote_text"], font=vf, fill=COL["navy"], anchor="mm")
    pill = shadowed(pill, COL["navy"], P(2), P(2))
    pill_y = min(P(468), y + P(12))
    if fx("throb"):
        anims.append(Throb(pill, eg.W / 2, pill_y + pill.height / 2, float(timing.get("vote", 4.7))))
    else:
        anims.append(eg.Anim(pill, (eg.W - pill.width) / 2, pill_y,
                             delay=float(timing.get("vote", 4.7))))

    logo = eg.build_logo_layer(0.0)
    if logo:
        anims.append(logo)

    start = conf["countdown_start"]
    digits = eg.CONFIG["countdown"]["digits"]
    diameter = P(54)
    for i, digit in enumerate(digits):
        sprite = eg.circle_sprite(diameter, COL["navy"])
        eg.ImageDraw.Draw(sprite).text((diameter / 2, diameter / 2 + P(1)), str(digit),
                                       font=head_font(28), fill=COL["yellow"], anchor="mm")
        last = i == len(digits) - 1
        anims.append(eg.Anim(sprite, eg.W / 2 - diameter / 2, P(512), delay=start + i,
                             until=None if last else start + i + 1, fade=(i == 0)))
    if fx("ring"):
        ring_cy = P(512) + diameter / 2
        for i in range(len(digits)):
            anims.append(RingTimer(eg.W / 2, ring_cy, diameter / 2 - P(5), start + i, COL["yellow"], P(4)))
    return eg.Scene(static, anims, conf["durations"][0])


# ---------------------------------------------------------------- scene 2: the verdict

def build_verdict_scene(row, base):
    P, COL = eg.P, eg.COL
    conf = cfg()
    timing = (conf.get("_timings") or {}).get("verdict", {})
    static = base.copy()
    d = eg.ImageDraw.Draw(static)
    wr.draw_title(d, conf["verdict_title"], cy=P(70))

    A, B = col("a_color"), col("b_color")
    G, R = col("hired_color"), col("rejected_color")
    win = row["winner"]
    cands = {"A": (A, wr.parse(row["answer_a"])), "B": (B, wr.parse(row["answer_b"]))}
    lose = "B" if win == "A" else "A"
    why_w = wr.parse(row["reason"])
    weak = row.get("weak_point", "").strip()
    gap = P(8)
    avail = P(496 - 100)

    for step in range(0, 10):
        k = 1.0 - 0.06 * step
        info = {}
        for key, (color, words) in cands.items():
            s, f, fb, lines = fit_answer(words, round(26 * k), 3)
            h = P(36) + len(lines) * P(s * 1.22) + P(12)
            if key == lose and weak:
                h += P(20)
            info[key] = (s, f, fb, lines, h)
        ws, wf, wbf, wl = layout(why_w, range(round(24 * k), 12, -1), P(312 - 40), 4, weight=500)
        wh = P(18) + P(18) + len(wl) * P(ws * 1.3) + P(16)
        if info["A"][4] + info["B"][4] + wh + 2 * gap <= avail:
            break
    y = P(100) + max(0, (avail - (info["A"][4] + info["B"][4] + wh + 2 * gap)) // 3)
    anims = []
    pos = {}
    winner_stamp = float(timing.get("winner_stamp", 1.6))
    loser_stamp = float(timing.get("loser_stamp", 2.5))
    for key in ("A", "B"):
        color, _ = cands[key]
        s, f, fb, lines, h = info[key]
        is_win = key == win
        base_fill = mix(color, (255, 255, 255), 0.88)

        def card(dim, is_win=is_win, color=color, s=s, f=f, fb=fb, lines=lines, h=h, key=key):
            GREY = (168, 170, 176)
            outline = G if (is_win and not dim) else (mix(color, GREY, 0.8) if dim else color)
            fill = base_fill if not dim else (236, 237, 240)
            sp = eg.rounded_sprite(P(BUB_W), h, P(18), fill, outline, P(3 if not is_win else 4))
            sd = eg.ImageDraw.Draw(sp)
            text_color = COL["navy"] if not dim else mix(COL["navy"], (255, 255, 255), 0.5)
            lf2 = head_font(12)
            wr.left_spaced(sd, f"CANDIDATE {key}", P(14), P(15), lf2, 0.12 * P(12),
                           color if not dim else mix(color, GREY, 0.8))
            for i, line in enumerate(lines):
                wr.draw_line(sd, line, P(BUB_W) / 2 - wr.line_width(line) / 2, P(36) + (i + 0.5) * P(s * 1.22),
                             f, fb, P(s), text_color, "box" if is_win else None, COL["yellow"], COL["navy"])
            if dim and weak and not is_win:
                wf2 = eg.get_font("fredoka", 600, P(13))
                sd.text((P(BUB_W) / 2, h - P(15)), weak, font=wf2, fill=R, anchor="mm")
            return shadowed(sp, mix(COL["navy"], (255, 255, 255), 0.55) if dim else COL["navy"])

        t_stamp = winner_stamp if is_win else loser_stamp
        av_win = avatar(key, color, P(AV))
        anims.append(eg.Anim(av_win, P(LEFT), y, delay=0.0 if key == "A" else 0.12))
        anims.append(eg.Anim(card(False), P(BUB_X), y, delay=0.0 if key == "A" else 0.12, until=t_stamp if not is_win else None))
        if is_win:
            anims.append(Pulse(P(BUB_X), y, P(BUB_W), h, G, t_stamp))
        else:
            anims.append(eg.Anim(card(True), P(BUB_X), y, delay=t_stamp, fade=False))
        pos[key] = (y, h)
        y += h + gap

    # stamps
    right = P(BUB_X) + P(BUB_W)
    s_win = stamp_sprite(conf["hired_text"], G)
    s_lose = stamp_sprite(conf["rejected_text"], R)
    win_cx, win_cy = right - s_win.width / 2 + P(6), pos[win][0] + P(18)
    why_delay = float(timing.get("why", 3.4))
    follow_delay = float(timing.get("follow", 5.2))
    anims.append(Stamp(s_win, win_cx, win_cy, delay=winner_stamp))
    anims.append(Stamp(s_lose, right - s_lose.width / 2 + P(6), pos[lose][0] + P(18), delay=loser_stamp))

    # why card
    why = shadowed(eg.rounded_sprite(P(312), wh, P(20), COL["cream"], COL["navy"], P(3)), COL["navy"])
    wd = eg.ImageDraw.Draw(why)
    lab = conf["why_label"].replace("{w}", win)
    lf = head_font(14)
    wr.left_spaced(wd, lab, P(20), P(18) + P(2), lf, 0.14 * P(14), G)
    for i, line in enumerate(wl):
        wr.draw_line(wd, line, P(20), P(18) + P(18) + (i + 0.5) * P(ws * 1.3), wf, wbf, P(ws), COL["navy"],
                     "box", COL["yellow"], COL["navy"])
    anims.append(eg.Anim(why, P(LEFT), y, delay=why_delay))

    logo = eg.build_logo_layer(conf["durations"][0])
    if logo:
        anims.append(logo)
    follow, icons = eg.build_social_follow_block(
        eg.CONFIG.get("branding", {}), origin=(P(24), P(510)), delay=follow_delay,
    )
    anims.append(eg.Anim(follow, P(24), P(510), delay=follow_delay))
    if icons:
        anims.append(icons)
    if fx("confetti"):
        anims.append(Confetti(win_cx, win_cy, 1.8, [G, COL["yellow"], A, B, (255, 255, 255)]))
    if fx("impact"):                      # last layers, so the shake and flash cover everything
        anims.append(Impact(1.8, 5, 0.4))
        anims.append(Impact(2.7, 3, 0.2))
    return eg.Scene(static, anims, conf["durations"][1])


def build_scenes(row, base):
    return [build_question_scene(row, base), build_verdict_scene(row, base)]


# ---------------------------------------------------------------- voice + audio

_AUDIO_CACHE = {}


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


def find_voice_file(folder, name):
    """Full path of a voice file given its name with or without extension, else None."""
    if not name:
        return None
    if os.path.isabs(name) and os.path.isfile(name):
        return name
    exts = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")
    candidates = [name] if os.path.splitext(name)[1].lower() in exts else [name + e for e in exts]
    for c in candidates:
        path = os.path.join(folder, c)
        if os.path.isfile(path):
            return path
    return None


def plan_voice(conf):
    """[(absolute start seconds, samples)] for the voice clips that exist (missing files are skipped)."""
    v = conf.get("voice") or {}
    if not v.get("enabled", True):
        return []
    folder = v.get("folder", "Audio/Voice/Hired")
    folder = folder if os.path.isabs(folder) else os.path.abspath(os.path.join(PROJECT_ROOT, folder))
    gain = float(v.get("gain", 1.0))
    q_len, a_len = conf["durations"]
    starts = {"question": 0.0, "verdict": q_len}
    lens = {"question": q_len, "verdict": a_len}
    clips = []
    for spec in v.get("clips", []):
        name = spec.get("file")
        scene = spec.get("scene", "question")
        if scene not in starts:
            continue
        path = find_voice_file(folder, name)
        if path is None:
            eg.note_once(f"Note: voice file '{name}' was not found in {folder} - that voice line is skipped.")
            continue
        data = decode_audio(path)
        if data is None:
            continue
        length = len(data) / eg.SAMPLE_RATE
        if "end_at" in spec:
            local = float(spec["end_at"]) - length
        else:
            local = float(spec.get("at", 0.0))
            if local < 0:
                local = lens[scene] + local - length
        clips.append((max(0.0, starts[scene] + local), data * gain))
    return clips


def build_audio(path):
    conf = cfg()
    audio = eg.CONFIG["audio"]
    q_len, a_len = conf["durations"]
    sr = eg.SAMPLE_RATE
    total = q_len + a_len
    buf = np.zeros(int((total + 0.5) * sr))
    vol = audio["volume"]
    start = conf["countdown_start"]
    digits = len(eg.CONFIG["countdown"]["digits"])
    clips = plan_voice(conf)
    voiced = bool(clips)
    timings = conf.get("_timings") or {}
    question_timing = timings.get("question", {})
    verdict_timing = timings.get("verdict", {})
    duck = float((conf.get("voice") or {}).get("music_duck", 0.45))

    mixer = getattr(eg, "mix_music_ducked", None)
    if mixer:
        mixer(buf, total, script_name="hired", plan={"on": voiced, "clips": clips, "duck": duck})
    elif hasattr(eg, "mix_background_music"):
        eg.mix_background_music(buf, total, script_name="hired")
    if voiced:
        vol *= float((conf.get("voice") or {}).get("effects_scale", 0.5))

    # chat sounds: a soft pop for every bubble / typing start
    a_dots = float(question_timing.get("candidate_a_dots", 1.5))
    b_dots = float(question_timing.get("candidate_b_dots", 2.9))
    for t in (0.3, a_dots, b_dots):
        eg.add_tone(buf, t, 720, 0.07, vol * 0.3, decay=45)
    for t in (a_dots, b_dots):
        for k in range(3):
            eg.add_tone(buf, t + 0.18 * k, 980, 0.04, vol * 0.12, decay=90)
    # drumroll tension into the countdown, then the countdown ticks
    if audio.get("riser", True):
        eg.add_riser(buf, start, digits, 200, 900, vol * 0.2)
    for i, hz in enumerate(audio["tick_hz"][:digits]):
        eg.add_tone(buf, start + i, hz, 0.18, vol * 0.7, decay=14)
    # verdict: big thud when each stamp lands
    winner_stamp = float(verdict_timing.get("winner_stamp", 1.6))
    loser_stamp = float(verdict_timing.get("loser_stamp", 2.5))
    why_delay = float(verdict_timing.get("why", 3.4))
    for t, hz in ((q_len + winner_stamp + 0.2, 110), (q_len + loser_stamp + 0.2, 80)):
        eg.add_tone(buf, t, hz, 0.28, vol * 1.0, decay=11)
        eg.add_tone(buf, t, hz * 3.1, 0.08, vol * 0.5, decay=40)
    eg.add_tone(buf, q_len + winner_stamp + 0.2, 1046.5, 0.5, vol * 0.5, decay=6)  # winner chime
    eg.add_tone(buf, q_len + winner_stamp + 0.3, 1568.0, 0.6, vol * 0.4, decay=6)
    eg.add_tone(buf, q_len + why_delay, 520, 0.08, vol * 0.25, decay=40)       # why card

    for t0, samples in clips:
        i = int(t0 * sr)
        if i < len(buf):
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


def main():
    parser = argparse.ArgumentParser(description="Generate 'Hired or Rejected?' interview videos.")
    parser.add_argument("--input", default=None, help="CSV file or Google Sheet CSV link (overrides config).")
    parser.add_argument("--output", default=os.path.join(PROJECT_ROOT, "Output", "Hired"))
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"))
    parser.add_argument("--fonts", default=None)
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--style-start", type=int, default=0)
    parser.add_argument("--tts", action="store_true", help="Synthesize narration for each video with edge-tts.")
    args = parser.parse_args()
    if not os.path.isabs(args.output):
        args.output = os.path.abspath(os.path.join(PROJECT_ROOT, args.output))
    if not os.path.isabs(args.config):
        args.config = os.path.abspath(os.path.join(PROJECT_ROOT, args.config))

    config = eg.apply_script_overrides(eg.load_config(args.config), "hired")
    merged = eg.deep_merge(copy.deepcopy(HR_DEFAULTS), config.get("hired", {}))
    config["hired"] = merged
    config["wrongright"] = merged               # the shared sheet loader reads this key
    if not (isinstance(merged["durations"], list) and len(merged["durations"]) == 2):
        merged["durations"] = list(HR_DEFAULTS["durations"])
    config["video"]["durations"] = merged["durations"]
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
    tts_settings = None
    if args.tts and merged.get("voice", {}).get("enabled", True):
        if tts_helper is None:
            eg.note_once("Note: --tts needs tts_helper.py and edge-tts. Run: python -m pip install edge-tts")
        else:
            tts_settings = tts_helper.settings(config, "hired")

    styles, mode = eg.get_styles(config, "hired")
    base_cache, last = {}, None
    os.makedirs(args.output, exist_ok=True)

    for i, row in enumerate(rows, 1):
        missing = [k for k in REQUIRED if not row.get(k)]
        if missing:
            raise SystemExit(f"Row {i}: missing value for {', '.join(missing)}")
        row["winner"] = row["winner"].strip().upper()[:1]
        if row["winner"] not in ("A", "B"):
            raise SystemExit(f"Row {i}: winner must be A or B.")
        if styles:
            idx = eg.pick_style_index(len(styles), i - 1 + args.style_start, mode, last)
            last = idx
            eg.configure(eg.build_style_config(config, styles[idx]))
            if idx not in base_cache:
                base_cache[idx] = iv.office_base(eg.make_base(), eg.CONFIG["hired"])
            base = base_cache[idx]
            print(f"Row {i}: style '{styles[idx].get('name', idx)}'")
        else:
            eg.configure(config)
            base = base_cache.setdefault(None, iv.office_base(eg.make_base(), eg.CONFIG["hired"]))
        eg.CONFIG["video"]["durations"] = list(eg.CONFIG["hired"]["durations"])
        eg.CONFIG["countdown"]["start_at"] = eg.CONFIG["hired"]["countdown_start"]
        if tts_settings is not None:
            voice_settings = tts_helper.for_video(tts_settings)
            eg.CONFIG["hired"]["voice"] = tts_voice_for_video(
                config, eg.CONFIG["hired"], voice_settings, row=row,
            )
            eg.CONFIG["video"]["durations"] = list(eg.CONFIG["hired"]["durations"])
            eg.CONFIG["countdown"]["start_at"] = eg.CONFIG["hired"]["countdown_start"]

        if args.preview:
            scenes = build_scenes(row, base)
            conf = eg.CONFIG["hired"]
            shots = [("question", scenes[0], conf["countdown_start"] + 0.4), ("typing", scenes[0], 3.2),
                     ("verdict", scenes[1], 2.9), ("slam", scenes[1], 2.0)]
            for name, scene, t in shots:
                p = os.path.join(args.output, f"preview_{i:03d}_{name}.png")
                scene.render(t).save(p)
                print(f"Created: {p}")
        else:
            path = os.path.join(args.output, f"hired_{i:03d}_{wr.slug(row['question'])}.mp4")
            eg.make_video(row, path, base, scenes_fn=build_scenes, audio_fn=build_audio)
            print(f"Created: {path}")


if __name__ == "__main__":
    main()
