"""
Christmas and New Year Shorts Generator
Creates 9:16 (1080x1920) English-quiz videos with a festive look: falling snow, a candy-cane border,
twinkling Christmas lights, pine trees with glowing baubles and gift boxes - or, for the New Year look,
a night-city skyline with a big "2027" and fireworks. All decorations are drawn with code
(christmas_decor.py), and you can add your own animated GIF / WebP / PNG decorations in config.json.

It is built on the Diwali generator (same layout, timing, countdown and answer card), so the videos feel
like part of the same family. Keep this folder next to Scripts/diwali/ and english_short_generator.py.

Flow of each video (about 13.5 seconds):
  1. Question    - title, sentence with a blank, options A/B/C slide in, 3-2-1 counter
  2. Explanation - correct answer, a "WHY?" card, follow line, festive chime

CONTENT (same columns as the English quiz; use a new tab in your Google Sheet, or a CSV):
    question, option_a, option_b, option_c, correct_option, explanation, example (optional)
    correct_option is A, B or C.  Wrap a word in *stars* to highlight it.
    Options may be written plain ("goes") or with a label ("B. goes"); both work.
    (Extra columns such as yt_title, description, hashtags are ignored by the video.)

WHERE THE DATA COMES FROM (first match wins)
    --input file-or-url          the file or sheet link you give on the command line
    christmas.sheet_url          a Google Sheets link in config.json (share it as "Anyone with the link: Viewer")
    christmas.csv_fallback       Input/Christmas/christmas_quiz.csv  (also used if the sheet cannot be reached)

THEMES (config.json -> "christmas" -> "themes"; the built-in four are used when you leave it out)
    christmas-night   deep green, red and white candy border, gold star
    snowy-blue        icy blue, white border, snowy trees
    new-year-gold     midnight blue and gold, city skyline, "2027", fireworks
    candy-red         warm red, cream border
"theme_mode": "cycle" goes through them in order, "random" picks one per video.
A theme can have its own "title" (the New Year look says NEW YEAR QUIZ).

Run:
    python christmas_short_generator.py
    python christmas_short_generator.py --preview               PNG stills only (fast, to check the look)
    python christmas_short_generator.py --limit 3               only the first 3 rows
    python christmas_short_generator.py --theme new-year-gold   use one theme for every video
    python christmas_short_generator.py --theme-start 2         cycle begins at the 3rd theme
    python christmas_short_generator.py --input my.csv --output videos_xmas
"""
import argparse
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
for candidate in (HERE, os.path.abspath(os.path.join(HERE, "..")), os.path.abspath(os.path.join(HERE, "..", "diwali")), PROJECT_ROOT):
    if candidate and candidate not in sys.path:
        sys.path.insert(0, candidate)
try:
    import english_short_generator as eg
except ImportError:
    raise SystemExit("english_short_generator.py could not be found. Make sure it is in the project Scripts folder.")
try:
    import diwali_short_generator as base
except ImportError:
    raise SystemExit("diwali_short_generator.py could not be found. Keep the Scripts/diwali folder in the project.")
import christmas_decor as cd


def theme(name, title, top, bottom, **kw):
    t = {"name": name, "title": title, "bg_top": top, "bg_bottom": bottom}
    t.update(kw)
    return t


BULBS_CHRISTMAS = [[232, 52, 62], [255, 205, 70], [255, 245, 220], [110, 220, 140], [110, 170, 255]]
BULBS_ICE = [[190, 228, 255], [255, 255, 255], [255, 224, 120], [255, 120, 150], [120, 220, 200]]
BULBS_GOLD = [[255, 205, 80], [255, 240, 200], [235, 235, 245], [255, 170, 120], [255, 120, 170]]
FIREWORKS_GOLD = [[[255, 214, 102], [255, 240, 180]], [[235, 235, 255], [255, 255, 255]],
                  [[255, 120, 170], [255, 190, 214]], [[110, 220, 255], [200, 240, 255]]]

THEMES = [
    theme("christmas-night", "CHRISTMAS QUIZ", [7, 40, 36], [14, 84, 60],
          text=[255, 246, 226], card_fill=[9, 50, 42], card_outline=[236, 182, 56], accent=[255, 205, 70], ink=[8, 38, 32],
          correct=[34, 168, 96], correct_text=[255, 255, 255], band=[196, 30, 48], band2=[255, 250, 240],
          frame_line=[255, 214, 110], mandala=[255, 255, 255], wire=[150, 126, 70],
          tree=[28, 128, 74], tree_dark=[16, 92, 54], snow=[244, 250, 255], bulbs=BULBS_CHRISTMAS,
          ground="trees", watermark="snowflake", fireworks_on=False, fireworks=FIREWORKS_GOLD),
    theme("snowy-blue", "CHRISTMAS QUIZ", [12, 28, 76], [44, 102, 166],
          text=[240, 248, 255], card_fill=[16, 42, 98], card_outline=[176, 224, 255], accent=[255, 232, 140], ink=[14, 34, 80],
          correct=[30, 160, 130], correct_text=[255, 255, 255], band=[38, 126, 206], band2=[255, 255, 255],
          frame_line=[200, 232, 255], mandala=[255, 255, 255], wire=[120, 150, 190],
          tree=[34, 140, 122], tree_dark=[20, 100, 96], snow=[248, 252, 255], bulbs=BULBS_ICE,
          ground="trees", watermark="snowflake", fireworks_on=False, fireworks=FIREWORKS_GOLD),
    theme("new-year-gold", "NEW YEAR QUIZ", [5, 7, 24], [30, 24, 66],
          text=[255, 246, 220], card_fill=[17, 17, 48], card_outline=[255, 205, 80], accent=[255, 205, 80], ink=[22, 18, 40],
          correct=[22, 152, 112], correct_text=[255, 255, 255], band=[214, 164, 40], band2=[214, 164, 40],
          frame_line=[255, 226, 140], mandala=[255, 205, 80], wire=[150, 120, 60],
          tree=[28, 128, 74], tree_dark=[16, 92, 54], snow=[244, 250, 255], bulbs=BULBS_GOLD,
          ground="skyline", watermark="2027", fireworks_on=True, fireworks=FIREWORKS_GOLD),
    theme("candy-red", "CHRISTMAS QUIZ", [104, 10, 28], [172, 28, 50],
          text=[255, 244, 230], card_fill=[84, 8, 24], card_outline=[255, 226, 160], accent=[255, 226, 130], ink=[84, 8, 24],
          correct=[20, 144, 94], correct_text=[255, 255, 255], band=[255, 255, 255], band2=[204, 34, 52],
          frame_line=[255, 226, 160], mandala=[255, 255, 255], wire=[170, 120, 80],
          tree=[24, 114, 66], tree_dark=[14, 82, 48], snow=[255, 250, 246], bulbs=BULBS_CHRISTMAS,
          ground="trees", watermark="snowflake", fireworks_on=False, fireworks=FIREWORKS_GOLD),
]

COLOR_KEYS = ["bg_top", "bg_bottom", "text", "card_fill", "card_outline", "accent", "ink", "correct", "correct_text",
              "band", "band2", "frame_line", "mandala", "wire", "tree", "tree_dark", "snow"]

CHRISTMAS_DEFAULTS = {
    "sheet_url": "",
    "csv_fallback": "Input/Christmas/christmas_quiz.csv",
    "cache_file": "Testing/christmas_sheet_cache.csv",
    "title": "CHRISTMAS QUIZ",
    "instruction": "Choose the correct word",
    "answer_label": "ANSWER",
    "why_label": "WHY?",
    "follow_title": "FOLLOW US",
    "durations": [6.5, 7.0],
    "countdown_start": 5.0,
    "theme_mode": "cycle",
    "themes": THEMES,
    "decor": {
        "watermark": {"enabled": True, "alpha": 0.10},
        "border": {"candy": True},
        "string_lights": {"enabled": True, "swags": 3, "bulbs_per_swag": 6},
        "snow": {"enabled": True, "count": 90},
        "ground": {"enabled": True, "trees": 4, "base_y": 626},
        "twinkles": {"enabled": True, "count": 28},
        "fireworks": {
            "enabled": True, "particles": 72, "question_opacity": 0.75, "answer_opacity": 0.65,
            "answer_in_front": True,
            "question": [[0.7, 62, 168, 62, 0], [1.9, 300, 205, 58, 1], [3.3, 180, 160, 70, 2], [4.4, 62, 215, 54, 3],
                         [4.9, 300, 165, 56, 0]],
            "answer": [[0.15, 180, 435, 90, 0], [0.8, 50, 105, 56, 2], [1.2, 312, 118, 56, 1], [2.5, 180, 425, 84, 3],
                       [3.6, 58, 425, 62, 1], [4.2, 302, 420, 62, 0], [5.0, 180, 435, 80, 2]],
        },
        "assets": [],
    },
    "sounds": {
        "fireworks": False, "chime": True, "clock_ticks": True, "clock_tick_volume": 0.08,
        "digit_tone_volume": 0.8, "transition_voice": False,
        "effects_volume": 0.18, "option_blips": False, "riser": False,
        "music": {"enabled": True, "folder": "Audio/Christmas", "count": 1, "volume": 0.18, "crossfade": 1.2,
                  "fade_in": 0.4, "fade_out": 1.2, "random_start": False, "shuffle": True,
                  "extensions": [".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"]},
    },
}

# ---- make the Diwali generator work on the "christmas" settings with the festive decorations
base.dd = cd
base.conf = lambda: eg.CONFIG["christmas"]
base.DEFAULT_THEME = THEMES[0]
base.COLOR_KEYS = COLOR_KEYS


def has_audio(folder):
    full = folder if os.path.isabs(folder) else os.path.join(PROJECT_ROOT, folder)
    return os.path.isdir(full) and any(f.lower().endswith((".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus")) for f in os.listdir(full))


def main():
    default_output = os.path.join(PROJECT_ROOT, "Output", "Christmas")
    parser = argparse.ArgumentParser(description="Generate Christmas and New Year themed English quiz videos.")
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
    c = eg.deep_merge(copy.deepcopy(CHRISTMAS_DEFAULTS), config.get("christmas", {}))
    config["christmas"] = c
    durations = c["durations"]
    if not (isinstance(durations, list) and len(durations) == 2 and all(x > 0 for x in durations)):
        print("Note: christmas.durations must be two numbers. Using defaults.")
        c["durations"] = list(CHRISTMAS_DEFAULTS["durations"])
    music = c["sounds"].get("music") or {}
    if music.get("enabled") and not has_audio(music.get("folder", "Audio/Christmas")) and has_audio("Audio/General"):
        print("Note: no music in Audio/Christmas - using Audio/General. Add Christmas music there to change it.")
        music["folder"] = "Audio/General"
    config["video"]["durations"] = c["durations"]
    config["countdown"]["start_at"] = c["countdown_start"]
    eg.configure(config)
    eg.FONT_DIRS.insert(0, args.fonts or os.path.join(PROJECT_ROOT, config["fonts_dir"]))

    rows, source = base.load_rows(args, c)
    if not rows:
        raise SystemExit("The data has no question rows.")
    if args.limit:
        rows = rows[: args.limit]
    print(f"Read {len(rows)} question(s) from {source}.")

    themes = c["themes"] or THEMES
    if args.theme:
        themes = [t for t in themes if t.get("name") == args.theme]
        if not themes:
            raise SystemExit(f"No theme named '{args.theme}'. Names: " + ", ".join(t.get("name", "?") for t in c["themes"]))
    mode = c.get("theme_mode", "cycle")
    print(f"Themes: {[t.get('name') for t in themes]} (mode: {mode})")

    default_title = c["title"]
    packs, last = {}, None
    os.makedirs(args.output, exist_ok=True)
    for i, row in enumerate(rows, 1):
        eg.check_row(row, i)
        idx = eg.pick_style_index(len(themes), i - 1 + args.theme_start, mode, last)
        last = idx
        if idx not in packs:
            packs[idx] = base.make_pack(themes[idx], c["decor"])
        pack = packs[idx]
        c["title"] = themes[idx].get("title") or default_title          # e.g. the New Year look says NEW YEAR QUIZ
        print(f"Row {i}: theme '{themes[idx].get('name', idx)}'")

        if args.preview:
            scenes = base.build_scenes(row, pack)
            q = os.path.join(args.output, f"preview_{i:03d}_question.png")
            a = os.path.join(args.output, f"preview_{i:03d}_answer.png")
            scenes[0].render(c["countdown_start"] + 1.8).save(q)
            scenes[1].render(1.1).save(a)
            print(f"Created: {q}\nCreated: {a}")
        else:
            path = os.path.join(args.output, f"christmas_quiz_{i:03d}.mp4")
            eg.make_video(row, path, pack, scenes_fn=base.build_scenes, audio_fn=base.build_audio)
            print(f"Created: {path}")

    if eg.MISSING_FONTS:
        print("\nNote: font files not found for: " + ", ".join(sorted(eg.MISSING_FONTS)) +
              ". A plain system font was used. See english_short_generator.py for the .ttf names.")


if __name__ == "__main__":
    main()
