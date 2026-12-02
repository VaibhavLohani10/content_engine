#!/usr/bin/env python3
"""Glue between content_engine and videoscheduler.

Looks at the freshly rendered videos in Output/<Format>/, finds the sheet row each one came from
(Input/<Format>/*.csv, synced by sync_google_sheets.py), and creates schedule rows for videoscheduler:
title, description and tags come from the yt_title / description / hashtags columns written by the Apps Script.
Each video gets the next free posting slot. Nothing is ever scheduled twice (ledger file).

Typical use (see daily.bat):
    python Scripts/make_schedule_rows.py --videoscheduler-dir ../video-scheduler --push-to-sheet

Without --videoscheduler-dir it only writes Output/schedule_rows.csv (paste it into the Schedule tab).
Use --push-to-sheet with --videoscheduler-dir to append to the configured Google Sheet; otherwise the
script appends to the scheduler project's schedule.csv. Use --dry-run to see the plan without writing.
"""
import argparse
import csv
import io
import json
import re
import shutil
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# ---- one entry per format: output folder, input csv, key column, filename pattern, title fallback -------------
FORMATS = {
    "Quiz":        dict(csv="Input/Quiz/quiz_questions.csv",       key="question",       pat=r"^english_quiz_(\d+)$",             title="Can you answer this English quiz?"),
    "WordMeaning": dict(csv="Input/WordMeaning/word_meaning.csv", key="word",           pat=r"^word_(.+)$",                       title="Word of the day"),
    "Idioms":      dict(csv="Input/Idioms/idioms.csv",            key="idiom",          pat=r"^idiom_(\d+)_(.+)$",                title="English idiom of the day"),
    "WrongRight":  dict(csv="Input/WrongRight/wrong_right.csv",   key="correct_sentence", pat=r"^wrong_right_(\d+)_(.+)$",         title="Stop making this English mistake"),
    "Interview":   dict(csv="Input/Interview/interview.csv",      key="question",       pat=r"^interview_(\d+)_(.+)$",            title="Weak vs strong interview answer"),
    "Hired":       dict(csv="Input/Hired/hired.csv",              key="question",       pat=r"^hired_(\d+)_(.+)$",                title="Hired or Rejected?"),
    "Paragraph":   dict(csv="Input/Paragraph/paragraph.csv",      key="title",          pat=r"^paragraph_(\d+)_(.+)$",            title="Read this aloud: speaking practice"),
}
ORDER = ["Hired", "Quiz", "Interview", "Idioms", "WrongRight", "WordMeaning", "Paragraph"]  # round-robin order

COLUMNS = ["video_filename", "facebook_caption", "youtube_title", "youtube_description", "youtube_tags",
           "facebook_publish_date", "facebook_publish_time", "youtube_publish_date", "youtube_publish_time",
           "publish_facebook", "publish_youtube"]
LOG_COLUMNS = ["scheduled_at", "format", "source_key", "video_filename", "youtube_title", "hashtags",
               "slot_local", "source_file"]


def alnum(text):
    return re.sub(r"[^a-z0-9]+", "", str(text).replace("*", "").lower())


def read_csv_rows(path):
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in rows if any((v or "").strip() for v in r.values())]


def find_row(fmt, spec, stem, rows):
    """Return (row, how) for a video stem, or (None, reason)."""
    m = re.match(spec["pat"], stem)
    if not m:
        return None, "filename does not match the expected pattern"
    groups = m.groups()
    slug = alnum(groups[-1]) if len(groups) == 2 or fmt == "WordMeaning" else ""
    if slug:
        for r in rows:
            k = alnum(r.get(spec["key"], ""))
            if k and (k.startswith(slug) or (len(k) <= len(slug) and slug.startswith(k))):
                return r, "name"
    if groups[0].isdigit():
        i = int(groups[0])
        if 1 <= i <= len(rows):
            return rows[i - 1], "index (check this one)"
    return None, "no matching row in the CSV"


def hashtags_to_tags(tags):
    return ",".join(t.lstrip("#") for t in re.split(r"[\s,]+", tags) if t.strip("#"))


def build_row(fmt, spec, row):
    key = row.get(spec["key"], "")
    title = (row.get("yt_title") or "").strip() or spec["title"]
    title = title[:100]
    desc = (row.get("description") or "").strip()
    tags = (row.get("hashtags") or "").strip() or "#shorts #english #learnenglish"
    if "#shorts" not in tags.lower():
        tags += " #shorts"
    text = (desc + "\n\n" + tags).strip()
    return key, title, text, tags


def column_letter(number):
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def first_available_row(occupied_rows, required_rows):
    start = 2
    while any(row in occupied_rows for row in range(start, start + required_rows)):
        start += 1
    return start


def append_to_google_sheet(videoscheduler_dir, rows_out):
    """Write rows into the first available range on the scheduler's tab."""
    scheduler_root = Path(videoscheduler_dir).resolve()
    if str(scheduler_root) not in sys.path:
        sys.path.insert(0, str(scheduler_root))

    from video_scheduler.config import Settings
    from video_scheduler.errors import ConfigError, PublishError, ScheduleError
    from video_scheduler.google_auth import load_session
    from video_scheduler.google_http import GoogleApi
    from video_scheduler.schedule_io import INPUT_COLUMNS, normalize_header, rows_from_table

    try:
        settings = Settings.load(root=scheduler_root, need_google=True)
        if settings.schedule_source != "sheets":
            raise ConfigError("Set SCHEDULE_SOURCE=sheets in the daily workflow to use the Google Sheet.")

        api = GoogleApi(load_session(settings))
        tab = "'" + settings.sheet_tab.replace("'", "''") + "'"
        get_url = (
            f"https://sheets.googleapis.com/v4/spreadsheets/{settings.sheet_id}/values/"
            f"{quote(tab + '!A:ZZ', safe='')}"
        )
        table = api.request(
            "GET", get_url,
            params={"valueRenderOption": "UNFORMATTED_VALUE",
                    "dateTimeRenderOption": "SERIAL_NUMBER", "majorDimension": "ROWS"},
            what="read schedule sheet",
        ).json().get("values", [])
        existing_rows = rows_from_table(table)
        header = [normalize_header(value) for value in table[0]]
        missing = [column for column in INPUT_COLUMNS if column not in header]
        if missing:
            raise ScheduleError("Schedule tab is missing required columns: " + ", ".join(missing))

        existing_names = {
            str(row.values.get("video_filename", "")).strip().casefold()
            for row in existing_rows
        }
        new_rows = [
            row for row in rows_out
            if str(row["video_filename"]).strip().casefold() not in existing_names
        ]
        if not new_rows:
            print("No rows appended; every planned video filename is already in the Schedule tab.")
            return

        last_column = column_letter(len(header))
        start_row = first_available_row(
            {row.number for row in existing_rows},
            len(new_rows),
        )
        end_row = start_row + len(new_rows) - 1
        update_url = (
            f"https://sheets.googleapis.com/v4/spreadsheets/{settings.sheet_id}/values/"
            f"{quote(tab + f'!A{start_row}:{last_column}{end_row}', safe='')}"
        )
        values = [[row.get(column, "") for column in header] for row in new_rows]
        api.request(
            "PUT", update_url,
            params={"valueInputOption": "RAW"},
            json={"majorDimension": "ROWS", "values": values},
            what="write schedule rows",
        )
        print(
            f"Wrote {len(new_rows)} schedule row(s) to Google Sheet tab "
            f"'{settings.sheet_tab}' in rows {start_row}-{end_row}."
        )
    except (ConfigError, PublishError, ScheduleError) as exc:
        raise SystemExit(f"Could not append schedule rows to Google Sheets: {exc}") from exc


def parse_slots(text):
    out = []
    for part in text.split(","):
        h, m = part.strip().split(":")
        out.append((int(h), int(m)))
    return sorted(out)


def slot_iter(start_after, slots, tz):
    """Yield datetimes (tz-aware) strictly after start_after, following the daily slot list."""
    day = start_after.date()
    while True:
        for h, m in slots:
            dt = datetime(day.year, day.month, day.day, h, m, tzinfo=tz)
            if dt > start_after:
                yield dt
        day += timedelta(days=1)


def main():
    ap = argparse.ArgumentParser(description="Create videoscheduler rows for freshly rendered videos.")
    ap.add_argument("--output-root", default=str(ROOT / "Output"))
    ap.add_argument("--videoscheduler-dir", default=None,
                    help="Video scheduler project root; matching videos are copied into its videos/ folder")
    ap.add_argument("--push-to-sheet", action="store_true",
                    help="Append rows to the scheduler's configured Google Sheet instead of schedule.csv")
    ap.add_argument("--slots", default="08:00,10:00,12:00,14:00,16:00,18:00,20:00,21:30",
                    help="Daily posting times (24h, Asia/Kolkata), comma separated")
    ap.add_argument("--tz", default="Asia/Kolkata")
    ap.add_argument("--min-lead-min", type=int, default=45, help="First slot must be at least this far in the future")
    ap.add_argument("--max-age-hours", type=float, default=36, help="Only videos rendered in the last N hours (0 = all)")
    ap.add_argument("--max-per-day", type=int, default=0, help="Cap videos per calendar day (0 = number of slots)")
    ap.add_argument("--youtube-offset-min", type=int, default=0, help="Post on YouTube this many minutes after Facebook")
    ap.add_argument("--only", default=None, help="Comma list of formats, e.g. Quiz,Hired")
    ap.add_argument("--no-facebook", action="store_true")
    ap.add_argument("--no-youtube", action="store_true")
    ap.add_argument("--ledger", default=str(ROOT / "Output" / "schedule_ledger.json"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.push_to_sheet and not args.videoscheduler_dir:
        ap.error("--push-to-sheet requires --videoscheduler-dir")

    tz = ZoneInfo(args.tz)
    now = datetime.now(tz)
    slots = parse_slots(args.slots)
    per_day = args.max_per_day or len(slots)
    out_root = Path(args.output_root)
    ledger_path = Path(args.ledger)
    ledger = {"done": {}, "last_slot": None}
    if ledger_path.is_file():
        ledger.update(json.loads(ledger_path.read_text(encoding="utf-8")))

    wanted = [f.strip() for f in args.only.split(",")] if args.only else ORDER
    queues = {}
    problems = []
    for fmt in wanted:
        spec = FORMATS.get(fmt)
        folder = out_root / fmt
        if not spec or not folder.is_dir():
            continue
        rows = read_csv_rows(ROOT / spec["csv"])
        items = []
        for mp4 in sorted(folder.glob("*.mp4")):
            if args.max_age_hours and (time.time() - mp4.stat().st_mtime) > args.max_age_hours * 3600:
                continue
            row, how = find_row(fmt, spec, mp4.stem, rows)
            if row is None:
                problems.append(f"{fmt}/{mp4.name}: {how}")
                continue
            key, title, text, tags = build_row(fmt, spec, row)
            ledger_key = f"{fmt}|{alnum(key)}"
            if ledger_key in ledger["done"]:
                continue
            if "check" in how:
                problems.append(f"{fmt}/{mp4.name}: matched by row number; confirm it is {key[:50]!r}")
            items.append(dict(fmt=fmt, mp4=mp4, key=key, title=title, text=text, tags=tags, ledger_key=ledger_key))
        if items:
            queues[fmt] = items

    # round-robin across formats so each day has a mix
    plan = []
    while any(queues.values()):
        for fmt in wanted:
            if queues.get(fmt):
                plan.append(queues[fmt].pop(0))

    if not plan:
        print("Nothing new to schedule.")
        for p in problems:
            print("  skipped:", p)
        return 0

    earliest = now + timedelta(minutes=args.min_lead_min)
    start = earliest
    if ledger.get("last_slot"):
        last = datetime.fromisoformat(ledger["last_slot"]).astimezone(tz)
        start = max(start, last)
    per_day_count = {}
    gen = slot_iter(start, slots, tz)
    rows_out, log_out = [], []
    last_dt = None
    for item in plan:
        while True:
            dt = next(gen)
            d = dt.date().isoformat()
            if per_day_count.get(d, 0) < per_day:
                per_day_count[d] = per_day_count.get(d, 0) + 1
                break
        yt = dt + timedelta(minutes=args.youtube_offset_min)
        stamp = now.strftime("%Y%m%d")
        new_name = f"{stamp}_{item['mp4'].name}"
        rows_out.append({
            "video_filename": new_name,
            "facebook_caption": item["text"],
            "youtube_title": item["title"],
            "youtube_description": item["text"],
            "youtube_tags": hashtags_to_tags(item["tags"]),
            "facebook_publish_date": dt.strftime("%Y-%m-%d"), "facebook_publish_time": dt.strftime("%H:%M"),
            "youtube_publish_date": yt.strftime("%Y-%m-%d"), "youtube_publish_time": yt.strftime("%H:%M"),
            "publish_facebook": "FALSE" if args.no_facebook else "TRUE",
            "publish_youtube": "FALSE" if args.no_youtube else "TRUE",
        })
        log_out.append({"scheduled_at": now.strftime("%Y-%m-%d %H:%M"), "format": item["fmt"], "source_key": item["key"],
                        "video_filename": new_name, "youtube_title": item["title"], "hashtags": item["tags"],
                        "slot_local": dt.strftime("%Y-%m-%d %H:%M"), "source_file": str(item["mp4"])})
        item["new_name"] = new_name
        item["dt"] = dt
        last_dt = dt if last_dt is None or dt > last_dt else last_dt

    print(f"{len(plan)} video(s) to schedule:")
    for item in plan:
        print(f"  {item['dt']:%a %d %b %H:%M}  {item['fmt']:<11} {item['title'][:60]}")
    for p in problems:
        print("  note:", p)
    if args.dry_run:
        print("Dry run: nothing written.")
        return 0

    out_root.mkdir(parents=True, exist_ok=True)
    rows_path = out_root / "schedule_rows.csv"
    with open(rows_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows_out)
    print("Wrote", rows_path)

    if args.videoscheduler_dir:
        vs = Path(args.videoscheduler_dir).resolve()
        vids = vs / "videos"
        vids.mkdir(parents=True, exist_ok=True)
        for item in plan:
            shutil.copy2(item["mp4"], vids / item["new_name"])
        if args.push_to_sheet:
            append_to_google_sheet(vs, rows_out)
        else:
            sched = vs / "schedule.csv"
            new_file = not sched.is_file() or sched.stat().st_size == 0
            if not new_file:  # keep the existing header order
                with open(sched, newline="", encoding="utf-8-sig") as fh:
                    header = next(csv.reader(fh))
            else:
                header = COLUMNS
            with open(sched, "a", newline="", encoding="utf-8-sig" if new_file else "utf-8") as fh:
                w = csv.writer(fh)
                if new_file:
                    w.writerow(header)
                for r in rows_out:
                    w.writerow([r.get(h, "") for h in header])
            print(f"Appended rows to {sched}")
        print(f"Copied {len(plan)} video(s) to {vids}")
    else:
        print("Paste the rows into the Schedule tab, or re-run with --videoscheduler-dir to copy videos + append rows.")

    for item in plan:
        ledger["done"][item["ledger_key"]] = item["dt"].isoformat()
    ledger["last_slot"] = last_dt.isoformat()
    ledger_path.write_text(json.dumps(ledger, indent=1), encoding="utf-8")

    log_path = out_root / "upload_log.csv"
    new_log = not log_path.is_file()
    with open(log_path, "a", newline="", encoding="utf-8-sig" if new_log else "utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=LOG_COLUMNS)
        if new_log:
            w.writeheader()
        w.writerows(log_out)
    print("Logged to", log_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())