#!/usr/bin/env python3
"""Mark imported content rows in their source Google Sheets."""
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
API = "https://sheets.googleapis.com/v4/spreadsheets"
STATUS = "content created by script"
SOURCES = (
    ("Quiz", "data_source", "url"),
    ("WordMeaning", "word", "sheet_url"),
    ("Idioms", "idiom", "sheet_url"),
    ("WrongRight", "wrongright", "sheet_url"),
    ("Interview", "interview", "sheet_url"),
    ("Paragraph", "paragraph", "sheet_url"),
    ("Hired", "hired", "sheet_url"),
)


def parse_sheet_reference(url):
    spreadsheet = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", str(url or ""))
    gid = re.search(r"[?&#]gid=(\d+)", str(url or ""))
    if not spreadsheet:
        raise ValueError(f"Unrecognized Google Sheets URL: {url!r}")
    return spreadsheet.group(1), gid.group(1) if gid else "0"


def normalize_header(value):
    return re.sub(r"[\s\-]+", "_", str(value).strip().lower()) if value is not None else ""


def column_letter(number):
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def values_url(spreadsheet_id, a1):
    return f"{API}/{spreadsheet_id}/values/{quote(a1, safe='')}"


def sheet_tabs(api, spreadsheet_id):
    metadata = api.request(
        "GET", f"{API}/{spreadsheet_id}",
        params={"fields": "sheets.properties(sheetId,title)"},
        what="find source sheet tabs",
    ).json()
    return {
        str(sheet["properties"]["sheetId"]): sheet["properties"]["title"]
        for sheet in metadata.get("sheets", [])
    }


def update_tab_status(api, spreadsheet_id, tab_title):
    escaped_tab = "'" + tab_title.replace("'", "''") + "'"
    table = api.request(
        "GET", values_url(spreadsheet_id, escaped_tab + "!A:ZZ"),
        params={"valueRenderOption": "UNFORMATTED_VALUE",
                "dateTimeRenderOption": "SERIAL_NUMBER", "majorDimension": "ROWS"},
        what=f"read {tab_title} source rows",
    ).json().get("values", [])
    if not table or not table[0]:
        raise ValueError(f"Source tab '{tab_title}' has no header row.")

    header = [normalize_header(cell) for cell in table[0]]
    status_index = next((i for i, name in enumerate(header) if name == "status"), None)
    if status_index is None:
        status_index = len(header)
        status_cell = f"{escaped_tab}!{column_letter(status_index + 1)}1"
        api.request(
            "PUT", values_url(spreadsheet_id, status_cell),
            params={"valueInputOption": "RAW"}, json={"values": [["status"]]},
            what=f"add status header to {tab_title}",
        )

    updates = [
        [STATUS if any(str(value).strip() for i, value in enumerate(row) if i != status_index) else ""]
        for row in table[1:]
    ]
    if updates:
        last_row = len(table)
        status_range = (
            f"{escaped_tab}!{column_letter(status_index + 1)}2:"
            f"{column_letter(status_index + 1)}{last_row}"
        )
        api.request(
            "PUT", values_url(spreadsheet_id, status_range),
            params={"valueInputOption": "RAW"}, json={"values": updates},
            what=f"write content status to {tab_title}",
        )
    return sum(value[0] == STATUS for value in updates)


def mark_source_sheets(api, config):
    tabs_by_spreadsheet = {}
    for label, section, url_key in SOURCES:
        url = (config.get(section) or {}).get(url_key, "")
        spreadsheet_id, gid = parse_sheet_reference(url)
        if spreadsheet_id not in tabs_by_spreadsheet:
            tabs_by_spreadsheet[spreadsheet_id] = sheet_tabs(api, spreadsheet_id)
        tabs = tabs_by_spreadsheet[spreadsheet_id]
        tab_title = tabs.get(gid)
        if tab_title is None:
            raise ValueError(f"{label}: tab gid {gid} was not found in its spreadsheet.")
        count = update_tab_status(api, spreadsheet_id, tab_title)
        print(f"{label}: marked {count} non-empty row(s) as '{STATUS}'.")


def main():
    parser = argparse.ArgumentParser(
        description="Write the imported-content status to the configured source Google Sheets."
    )
    parser.add_argument("--config", default=str(ROOT / "config.json"))
    parser.add_argument("--scheduler-dir", default=str(ROOT.parent / "video-scheduler"),
                        help="Project containing the Google Sheets OAuth credentials.")
    args = parser.parse_args()

    try:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Could not read content config: {exc}") from exc

    scheduler_root = Path(args.scheduler_dir).resolve()
    if str(scheduler_root) not in sys.path:
        sys.path.insert(0, str(scheduler_root))

    from video_scheduler.config import Settings
    from video_scheduler.errors import ConfigError, PublishError, ScheduleError
    from video_scheduler.google_auth import load_session
    from video_scheduler.google_http import GoogleApi

    try:
        settings = Settings.load(root=scheduler_root, need_google=True)
        if settings.schedule_source != "sheets":
            raise ConfigError("Set SCHEDULE_SOURCE=sheets to update content-sheet statuses.")
        api = GoogleApi(load_session(settings))
        mark_source_sheets(api, config)
    except (ConfigError, PublishError, ScheduleError, ValueError) as exc:
        raise SystemExit(f"Could not update source-sheet statuses: {exc}") from exc


if __name__ == "__main__":
    main()
