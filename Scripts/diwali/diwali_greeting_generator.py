"""
Diwali Greeting Shorts Generator  -  "wrong sentence -> correct sentence"
Creates 9:16 (1080x1920) videos with the same festive Diwali look as diwali_short_generator.py
(themes, fairy lights, diyas, fireworks, music, social icons, your own GIF/WebP/PNG decorations).

Keep english_short_generator.py, diwali_decor.py and diwali_short_generator.py in the same folder as this
script. Nothing in those files is changed.

Flow of each video:
  1. Question    - title, the WRONG greeting on a card, "fix it" hint, 3-2-1 counter, fireworks
  2. Answer      - the wrong greeting struck through, the CORRECT greeting on a green card,
                   a "WHY?" card, follow line, fireworks

GOOGLE SHEET / CSV COLUMNS (first row = headers; use a new tab):
    wrong_sentence, correct_sentence, explanation (optional), example (optional)
    Wrap the wrong/right word in *stars* to highlight it:
        wrong_sentence:   May this Diwali *brings* you joy.
        correct_sentence: May this Diwali *bring* you joy.
    (Stars are hidden in the question, so the mistake is not given away. On the answer they are marked.)

WHERE THE DATA COMES FROM (first match wins)
    --input file-or-url               the file or sheet link given on the command line
    diwali_greetings.sheet_url        a Google Sheets link in config.json (share: "Anyone with the link: Viewer")
    diwali_greetings.csv_fallback     Input/Diwali/diwali_greetings.csv (also used if the sheet cannot be reached)

SETTINGS: config.json -> "diwali_greetings" (own sheet, title and labels). Themes, decorations, sounds and
music are taken from the "diwali" block, so they only need to be set once. Anything you also write inside
"diwali_greetings" (for example its own "sounds" or "themes") overrides the Diwali one.

Run:
    python diwali_greeting_generator.py
    python diwali_greeting_generator.py --preview            PNG stills only
    python diwali_greeting_generator.py --limit 3
    python diwali_greeting_generator.py --theme royal-magenta
    python diwali_greeting_generator.py --input greetings.csv --output videos_greetings
"""
import argparse
import copy
import csv
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for candidate in (HERE, os.path.abspath(os.path.join(HERE, ".."))):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)
try:
    import diwali_short_generator as dq
except ImportError:
    raise SystemExit("diwali_short_generator.py could not be found. Keep it in the same folder as this script.")

eg, dd = dq.eg, dq.dd
Image, ImageDraw = eg.Image, eg.ImageDraw
P = eg.P

GREETING_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": "Input/Diwali/diwali_greetings.csv",
    "cache_file": "Testing/diwali_greetings_cache.csv",
    "title": "DIWALI GREETINGS",
    "instruction": "Spot the mistake",
    "hint": "Fix the greeting before the timer ends!",
    "wrong_label": "WRONG",
    "correct_label": "CORRECT",
    "answer_label": "SAY IT RIGHT",
    "why_label": "WHY?",
    "follow_title": "FOLLOW US",
    "durations": [6.5, 7.0],
    "countdown_start": 3.0,
}
WRONG_DEFAULT = (232, 74, 92)

ALIASES = {
    "wrong_sentence": ("wrong_sentence", "wrong", "incorrect", "incorrect_sentence", "wrong_greeting"),
    "correct_sentence": ("correct_sentence", "correct", "right_sentence", "correct_greeting"),
    "explanation": ("explanation", "why", "reason"),
    "example": ("example", "examples"),
}


def conf():
    return eg.CONFIG["diwali"]


# ---------------------------------------------------------------- data

def read_rows(source, cache_path):
    """Greeting rows from a local CSV or a public Google Sheet CSV link."""
    text = None
    if str(source).lower().startswith(("http://", "https://")):
        try:
            text = eg.download_sheet(source, cache_path)
        except eg.SheetError as err:
            print(f"Sheet problem: {err}")
            if not os.path.exists(cache_path):
                raise SystemExit(str(err))
            print(f"Using the last downloaded copy ({os.path.basename(cache_path)}) instead.")
    if text is None:
        path = cache_path if str(source).lower().startswith(("http://", "https://")) else source
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            text = handle.read()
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


def load_rows(args, c):
    def absolute(p):
        return p if os.path.isabs(p) else os.path.abspath(os.path.join(dq.PROJECT_ROOT, p))

    cache, local = absolute(c["cache_file"]), absolute(c["csv_fallback"])
    if args.input:
        if not args.input.lower().startswith(("http://", "https://")) and not os.path.exists(absolute(args.input)):
            raise SystemExit(f"Input file not found: {args.input}")
        src = args.input if args.input.lower().startswith("http") else absolute(args.input)
        return read_rows(src, cache), args.input
    url = str(c.get("sheet_url", "")).strip()
    if url.lower().startswith("http"):
        try:
            return read_rows(url, cache), "your Google Sheet"
        except SystemExit as err:
            print(f"Could not use the sheet: {err}")
            if not os.path.exists(local):
                raise
            print("Using the local CSV instead.")
    if not os.path.exists(local):
        raise SystemExit(f"No data found. Put your greetings in {os.path.relpath(local, dq.PROJECT_ROOT)}, "
                         "or set diwali_greetings.sheet_url in config.json, or use --input file.csv")
    return read_rows(local, cache), os.path.relpath(local, dq.PROJECT_ROOT)


def check_row(row, number):
    missing = [k for k in ("wrong_sentence", "correct_sentence") if not row.get(k)]
    if missing:
        raise SystemExit(f"Row {number}: missing value for {', '.join(missing)}")


# ---------------------------------------------------------------- drawing helpers

def wrong_color(T):
    return tuple(int(v) for v in T.get("wrong", WRONG_DEFAULT))


def icon(d, kind, cx, cy, r, color, width):
    if kind == "x":
        d.line((cx - r, cy - r, cx + r, cy + r), fill=color, width=width)
        d.line((cx - r, cy + r, cx + r, cy - r), fill=color, width=width)
    else:
        d.line((cx - r, cy, cx - r * 0.25, cy + r * 0.8, cx + r, cy - r * 0.7), fill=color, width=width, joint="curve")


def tag(d, x, y, kind, label, fill, color):
    """Small pill with an x / check mark and a label. Returns its height."""
    font = eg.get_font("poppins", 800, P(13))
    h, r = P(24), P(5)
    w = P(12) + 2 * r + P(6) + font.getlength(label) + P(12)
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=fill)
    icon(d, kind, x + P(12) + r, y + h / 2, r, color, max(2, P(2)))
    d.text((x + P(12) + 2 * r + P(6), y + h / 2 + 1), label, font=font, fill=color, anchor="lm")
    return h


def fit_lines(text, max_w, max_lines, sizes, plain=False):
    words = eg.parse_marks(text)
    if plain:
        for w in words:
            w["mark"] = False
    for size in sizes:
        font, bold = eg.get_font("fredoka", 600, P(size)), eg.get_font("fredoka", 700, P(size))
        lines = eg.wrap_words(words, font, bold, max_w)
        if len(lines) <= max_lines:
            break
    return size, font, bold, lines


def line_width(line):
    return line[-1]["x"] + line[-1]["w"]


def draw_centered(d, lines, cx, top, line_h, font, bold, size, mode, T):
    for i, line in enumerate(lines):
        dq.draw_rich(d, line, cx - line_width(line) / 2, top + (i + 0.5) * line_h, font, bold, P(size), mode, T)


def header(d, T, c, logo):
    W = eg.W
    title, max_title_w = c["title"], P(300)
    if logo is not None:                       # keep the title clear of a logo in a top corner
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
    inst = c["instruction"]
    f = eg.fit_font("bebas", 400, P(26), inst, P(300))
    pw, ph = f.getlength(inst) + P(28), P(32)
    px, py = W / 2 - pw / 2, P(95)
    d.rounded_rectangle((px, py, px + pw, py + ph), radius=P(12), fill=T["accent"], outline=T["card_outline"],
                        width=max(2, P(2)))
    d.text((W / 2, py + ph / 2), inst, font=f, fill=T["ink"], anchor="mm")


# ---------------------------------------------------------------- scenes

def wrong_card(T, text, label, max_h):
    """Big card with the wrong greeting (marks hidden so the mistake is not given away)."""
    inner = P(312 - 44)
    size, font, bold, lines = fit_lines(text, inner, 5, range(34, 19, -2), plain=True)
    line_h = P(size * 1.25)
    h = P(14) + P(24) + P(14) + len(lines) * line_h + P(20)
    card = eg.rounded_sprite(P(312), h, P(20), T["card_fill"], wrong_color(T), P(3))
    d = ImageDraw.Draw(card)
    tag(d, P(16), P(14), "x", label, wrong_color(T), (255, 255, 255))
    draw_centered(d, lines, P(156), P(14) + P(24) + P(14), line_h, font, bold, size, "hl", T)
    return card


def build_question_scene(row, pack):
    T, decor, c = pack["theme"], pack["decor"], conf()
    text = Image.new("RGBA", (eg.W, eg.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(text)
    logo = eg.build_logo_layer(0.0)
    header(d, T, c, logo)

    card = wrong_card(T, row["wrong_sentence"], c["wrong_label"], P(250))
    hint_font = eg.fit_font("fredoka", 600, P(22), c["hint"], P(300))
    hint_h = P(34)
    block = card.height + P(18) + hint_h
    top = P(140) + max(0, (P(380) - block) // 2)

    hint = Image.new("RGBA", (P(312), hint_h), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hint)
    dq.put_text(hd, (P(156), hint_h / 2), c["hint"], hint_font, T["accent"], T["shadow"], P(0.8))

    front = [eg.Anim(card, P(24), top, delay=0.2),
             eg.Anim(hint, P(24), top + card.height + P(18), delay=0.8),
             dq.countdown(T, eg.W / 2, P(546), c["countdown_start"], eg.CONFIG["countdown"]["digits"])]
    if logo:
        front.append(logo)
    behind, over = decor.layers("question", 0.0)
    ab, af = dq.asset_layers("question", c["durations"][0])
    return dq.LayeredScene(pack["base"], behind + ab, text, front + af + over, c["durations"][0])


def wrong_strip(T, text):
    """Small card: the wrong greeting struck through (mistake word in red)."""
    wc = wrong_color(T)
    dim = dq.dd.lerp_color(T["text"], T["card_fill"], 0.3)
    T2 = dict(T, text=dim, accent=wc)
    inner = P(312 - 64)
    size, font, bold, lines = fit_lines(text, inner, 2, range(19, 11, -1))
    line_h = P(size * 1.3)
    h = P(11) + len(lines) * line_h + P(11)
    card = eg.rounded_sprite(P(312), h, P(14), T["card_fill"], wc, P(2))
    d = ImageDraw.Draw(card)
    icon(d, "x", P(28), h / 2, P(6), wc, max(3, P(3)))
    cx = P(50) + (P(312) - P(50) - P(14)) / 2
    for i, line in enumerate(lines):
        y = P(11) + (i + 0.5) * line_h
        x0 = cx - line_width(line) / 2
        dq.draw_rich(d, line, x0, y, font, bold, P(size), "ul", T2)
        d.line((x0 - P(3), y + 1, x0 + line_width(line) + P(3), y + 1), fill=wc, width=max(2, P(2)))
    return card


def correct_card(T, text, label):
    T2 = dict(T, text=T["correct_text"])
    inner = P(312 - 44)
    size, font, bold, lines = fit_lines(text, inner, 3, range(30, 15, -2))
    line_h = P(size * 1.22)
    h = P(12) + P(24) + P(8) + len(lines) * line_h + P(14)
    card = eg.rounded_sprite(P(312), h, P(20), T["correct"], T["card_outline"], P(3))
    d = ImageDraw.Draw(card)
    tag(d, P(16), P(12), "check", label, T["correct_text"], T["correct"])
    draw_centered(d, lines, P(156), P(12) + P(24) + P(8), line_h, font, bold, size, "hl", T2)
    return card


def build_answer_scene(row, pack):
    T, decor, c = pack["theme"], pack["decor"], conf()
    W, q_len = eg.W, c["durations"][0]
    text = Image.new("RGBA", (eg.W, eg.H), (0, 0, 0, 0))
    d = ImageDraw.Draw(text)
    dq.put_text(d, (W / 2, P(87)), c["answer_label"], eg.get_font("bebas", 400, P(28)), T["accent"], T["shadow"], P(0.8))

    front = []
    logo = eg.build_logo_layer(q_len)
    if logo:
        front.append(logo)

    y = P(106)
    strip = wrong_strip(T, row["wrong_sentence"])
    front.append(eg.Anim(strip, P(24), y, delay=0.05))
    y += strip.height + P(8)

    good = correct_card(T, row["correct_sentence"], c["correct_label"])
    front.append(eg.Anim(good, P(24), y, delay=0.35))
    y += good.height + P(8)

    follow_y = 478
    if row.get("explanation"):
        room = P(468) - y
        why = dq.build_why_card(T, c["why_label"], row["explanation"], row.get("example", ""), room)
        if why.height > room and row.get("example"):          # not enough space: leave the example out
            why = dq.build_why_card(T, c["why_label"], row["explanation"], "", room)
        front.append(eg.Anim(why, P(24), y, delay=0.8))
        follow_y = max(follow_y, min(536, int((y + why.height) / P(1)) + 8))

    follow, icons = dq.follow_block(T, c["follow_title"], (P(24), P(follow_y)), 1.4)
    front.append(eg.Anim(follow, P(24), P(follow_y), delay=1.4))
    if icons is not None:
        front.append(icons)

    behind, over = decor.layers("answer", q_len)
    ab, af = dq.asset_layers("answer", q_len)
    return dq.LayeredScene(pack["base"], behind + ab, text, front + af + over, c["durations"][1])


def build_scenes(row, pack):
    c = conf()
    dq.TIMELINE["durations"] = list(c["durations"])
    bursts = []
    for scene, offset in (("question", 0.0), ("answer", c["durations"][0])):
        for b in pack["decor"].bursts(scene):
            bursts.append((offset + b[0], b[3] / eg.P(1)))
    dq.TIMELINE["bursts"] = sorted(bursts)
    return [build_question_scene(row, pack), build_answer_scene(row, pack)]


# ---------------------------------------------------------------- main

def main():
    default_output = os.path.join(dq.PROJECT_ROOT, "Output", "Diwali")
    parser = argparse.ArgumentParser(description="Generate Diwali greeting (wrong -> correct) videos.")
    parser.add_argument("--input", default=None, help="CSV file or Google Sheet link (overrides config).")
    parser.add_argument("--output", default=default_output, help="Folder for generated MP4 files.")
    parser.add_argument("--config", default=os.path.join(dq.PROJECT_ROOT, "config.json"), help="JSON file with your settings.")
    parser.add_argument("--fonts", default=None, help="Folder with the .ttf files (default: project fonts folder).")
    parser.add_argument("--preview", action="store_true", help="Only write PNG stills, no video.")
    parser.add_argument("--limit", type=int, default=None, help="Only the first N rows.")
    parser.add_argument("--theme", default=None, help="Use only this theme name for every video.")
    parser.add_argument("--theme-start", type=int, default=0, help="Which theme the cycle starts on (0 = first).")
    args = parser.parse_args()

    if not os.path.isabs(args.output):
        args.output = os.path.abspath(os.path.join(dq.PROJECT_ROOT, args.output))
    if not os.path.isabs(args.config):
        args.config = os.path.abspath(os.path.join(dq.PROJECT_ROOT, args.config))

    config = eg.load_config(args.config)
    # Diwali look/sounds/decor first, then this script's own identity, then anything set in "diwali_greetings".
    c = eg.deep_merge(copy.deepcopy(dq.DIWALI_DEFAULTS), config.get("diwali", {}))
    c = eg.deep_merge(c, GREETING_DEFAULTS)
    c = eg.deep_merge(c, config.get("diwali_greetings", {}))
    config["diwali"] = c                       # the shared Diwali code reads its settings from here
    durations = c["durations"]
    if not (isinstance(durations, list) and len(durations) == 2 and all(x > 0 for x in durations)):
        print("Note: durations must be two numbers. Using defaults.")
        c["durations"] = list(GREETING_DEFAULTS["durations"])
    config["video"]["durations"] = c["durations"]
    config["countdown"]["start_at"] = c["countdown_start"]
    eg.configure(config)
    eg.FONT_DIRS.insert(0, args.fonts or os.path.join(dq.PROJECT_ROOT, config["fonts_dir"]))

    rows, source = load_rows(args, c)
    if not rows:
        raise SystemExit("The data has no greeting rows.")
    if args.limit:
        rows = rows[: args.limit]
    print(f"Read {len(rows)} greeting(s) from {source}.")

    themes = c["themes"] or [dq.DEFAULT_THEME]
    if args.theme:
        themes = [t for t in themes if t.get("name") == args.theme]
        if not themes:
            raise SystemExit(f"No theme named '{args.theme}'. Names: " + ", ".join(t.get("name", "?") for t in c["themes"]))
    mode = c.get("theme_mode", "cycle")
    print(f"Themes: {[t.get('name') for t in themes]} (mode: {mode})")

    packs, last = {}, None
    os.makedirs(args.output, exist_ok=True)
    for i, row in enumerate(rows, 1):
        check_row(row, i)
        idx = eg.pick_style_index(len(themes), i - 1 + args.theme_start, mode, last)
        last = idx
        if idx not in packs:
            packs[idx] = dq.make_pack(themes[idx], c["decor"])
        pack = packs[idx]
        print(f"Row {i}: theme '{themes[idx].get('name', idx)}'")

        if args.preview:
            scenes = build_scenes(row, pack)
            q = os.path.join(args.output, f"greeting_preview_{i:03d}_question.png")
            a = os.path.join(args.output, f"greeting_preview_{i:03d}_answer.png")
            scenes[0].render(c["countdown_start"] + 1.8).save(q)
            scenes[1].render(2.0).save(a)
            print(f"Created: {q}\nCreated: {a}")
        else:
            path = os.path.join(args.output, f"diwali_greeting_{i:03d}.mp4")
            eg.make_video(row, path, pack, scenes_fn=build_scenes, audio_fn=dq.build_audio)
            print(f"Created: {path}")

    if eg.MISSING_FONTS:
        print("\nNote: font files not found for: " + ", ".join(sorted(eg.MISSING_FONTS)) +
              ". A plain system font was used. See english_short_generator.py for the .ttf names.")


if __name__ == "__main__":
    main()