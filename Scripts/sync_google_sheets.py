import argparse
import json
import os
import re
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, ".."))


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


def download_csv(url, target_path):
    csv_url = normalize_google_sheet_csv_url(url)
    req = urllib.request.Request(csv_url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as err:
        raise RuntimeError(f"Google Sheets fetch failed for {url}: HTTP {err.code}")
    except (urllib.error.URLError, OSError) as err:
        raise RuntimeError(f"Google Sheets fetch failed for {url}: {err}")

    text = raw.decode("utf-8-sig", errors="replace")
    head = text[:600].lower()
    if "<html" in head or "<!doctype html" in head:
        raise RuntimeError(f"Google Sheets returned HTML instead of CSV for {url}. Check sharing settings.")

    os.makedirs(os.path.dirname(target_path) or ".", exist_ok=True)
    with open(target_path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return text


def resolve_project_path(path):
    if os.path.isabs(path):
        return path
    return os.path.abspath(os.path.join(PROJECT_ROOT, path))


def sync_target(label, source_url, local_path):
    local_path = resolve_project_path(local_path)
    if not source_url:
        raise RuntimeError(f"No Google Sheet URL configured for {label}.")
    print(f"Syncing {label} -> {local_path}")
    download_csv(source_url, local_path)
    print(f"Saved fresh data: {local_path}")


def main():
    parser = argparse.ArgumentParser(description="Refresh local Input CSV files from Google Sheets.")
    parser.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config.json"), help="Project config JSON.")
    parser.add_argument("--type", choices=["quiz", "word", "idiom", "diwali", "christmas", "wrongright", "interview", "paragraph", "hired", "all"], default="all")
    parser.add_argument("--exclude-diwali", action="store_true", help="Skip Diwali when syncing all content types.")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8") as handle:
        config = json.load(handle)

    if args.type in ("all", "quiz"):
        quiz_cfg = config.get("data_source", {})
        sync_target("quiz", quiz_cfg.get("url"), quiz_cfg.get("path", "Input/Quiz/quiz_questions.csv"))

    if args.type in ("all", "word"):
        word_cfg = config.get("word", {})
        sync_target("word", word_cfg.get("sheet_url"), word_cfg.get("csv_fallback", "Input/WordMeaning/word_meaning.csv"))

    if args.type in ("all", "idiom"):
        idiom_cfg = config.get("idiom", {})
        sync_target("idiom", idiom_cfg.get("sheet_url"), idiom_cfg.get("csv_fallback", "Input/Idioms/idioms.csv"))

    if args.type in ("all", "diwali") and not (args.type == "all" and args.exclude_diwali):
        diwali_cfg = config.get("diwali", {})
        sync_target("diwali", diwali_cfg.get("sheet_url"), diwali_cfg.get("csv_fallback", "Input/Diwali/diwali_quiz.csv"))

    if args.type == "christmas":
        christmas_cfg = config.get("christmas", {})
        sync_target("christmas", christmas_cfg.get("sheet_url"), christmas_cfg.get("csv_fallback", "Input/Christmas/christmas_quiz.csv"))

    if args.type in ("all", "wrongright"):
        wrongright_cfg = config.get("wrongright", {})
        sync_target("wrongright", wrongright_cfg.get("sheet_url"), wrongright_cfg.get("csv_fallback", "Input/WrongRight/wrong_right.csv"))

    if args.type in ("all", "interview"):
        interview_cfg = config.get("interview", {})
        sync_target("interview", interview_cfg.get("sheet_url"), interview_cfg.get("csv_fallback", "Input/Interview/interview.csv"))

    if args.type in ("all", "paragraph"):
        paragraph_cfg = config.get("paragraph", {})
        sync_target("paragraph", paragraph_cfg.get("sheet_url"), paragraph_cfg.get("csv_fallback", "Input/Paragraph/paragraph.csv"))

    if args.type in ("all", "hired"):
        hired_cfg = config.get("hired", {})
        sync_target("hired", hired_cfg.get("sheet_url"), hired_cfg.get("csv_fallback", "Input/Hired/hired.csv"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # pragma: no cover
        raise SystemExit(f"Sync failed: {exc}")
