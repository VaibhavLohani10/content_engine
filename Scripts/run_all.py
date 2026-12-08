import argparse
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "Scripts"
PYTHON = sys.executable


def run_script(script_name: str, *extra_args: str) -> None:
    script_path = SCRIPTS_DIR / script_name
    cmd = [PYTHON, str(script_path), *extra_args]
    print(f"\n=== Running: {' '.join(cmd)} ===")
    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def clear_existing_videos(output_dir: Path) -> None:
    if not output_dir.is_dir():
        return
    for path in output_dir.iterdir():
        if path.is_file() and path.suffix.lower() == ".mp4":
            path.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh Google Sheets and generate short-form content.")
    parser.add_argument("type", nargs="?", choices=["quiz", "word", "idiom", "diwali", "christmas", "wrongright", "interview", "paragraph", "hired", "all"], default="all", help="Content type to render. Use 'all' for the standard pipeline (excludes Diwali and Christmas).")
    parser.add_argument("--skip-sync", action="store_true", help="Skip the Google Sheets refresh step and use the current local Input CSVs.")
    parser.add_argument("--preview", action="store_true", help="Write PNG previews to the Testing folder instead of final MP4 output.")
    parser.add_argument("--limit", type=int, default=None, help="Only generate the first N rows for each selected content type. Useful for quick 1-2 video tests.")
    parser.add_argument("--output-root", default=None, help="Override the output base folder. Defaults to Testing for preview or Output for final render.")
    parser.add_argument("--tts", action="store_true", help="Enable Edge TTS for Interview, Paragraph, and Hired generation.")
    args = parser.parse_args()

    if args.tts and args.type not in ("all", "interview", "paragraph", "hired"):
        parser.error("--tts is only available for interview, paragraph, and hired content types.")

    if args.type == "all":
        if not args.skip_sync:
            run_script("sync_google_sheets.py", "--type", "all", "--exclude-diwali")

        output_root = Path(args.output_root).resolve() if args.output_root else (PROJECT_ROOT / ("Testing" if args.preview else "Output"))

        render_targets = {
            "quiz": ("english_short_generator.py", output_root / "Quiz"),
            "word": ("word_short_generator.py", output_root / "WordMeaning"),
            "idiom": ("idiom_short_generator.py", output_root / "Idioms"),
            "wrongright": ("Wrong_right_short_generator.py", output_root / "WrongRight"),
            "interview": ("interview_short_generator.py", output_root / "Interview"),
            "paragraph": ("paragraph_short_generator.py", output_root / "Paragraph"),
            "hired": ("hired_short_generator.py", output_root / "Hired"),
        }

        for script_name, out_dir in render_targets.values():
            clear_existing_videos(out_dir)
            command = ["--output", str(out_dir)]
            if args.preview:
                command.insert(0, "--preview")
            if args.limit is not None:
                command.extend(["--limit", str(args.limit)])
            if args.tts and script_name in ("interview_short_generator.py", "paragraph_short_generator.py", "hired_short_generator.py"):
                command.append("--tts")
            run_script(script_name, *command)

        print("\nAll content generated successfully.")
        return

    if not args.skip_sync:
        sync_target = {
            "quiz": "quiz",
            "word": "word",
            "idiom": "idiom",
            "diwali": "diwali",
            "christmas": "christmas",
            "wrongright": "wrongright",
            "interview": "interview",
            "paragraph": "paragraph",
            "hired": "hired",
        }[args.type]
        run_script("sync_google_sheets.py", "--type", sync_target)

    script_map = {
        "quiz": "english_short_generator.py",
        "word": "word_short_generator.py",
        "idiom": "idiom_short_generator.py",
        "diwali": "diwali/diwali_short_generator.py",
        "christmas": "christmas/christmas_short_generator.py",
        "wrongright": "Wrong_right_short_generator.py",
        "interview": "interview_short_generator.py",
        "paragraph": "paragraph_short_generator.py",
        "hired": "hired_short_generator.py",
    }
    output_root = Path(args.output_root).resolve() if args.output_root else (PROJECT_ROOT / ("Testing" if args.preview else "Output"))
    out_dir = {
        "quiz": output_root / "Quiz",
        "word": output_root / "WordMeaning",
        "idiom": output_root / "Idioms",
        "diwali": output_root / "Diwali",
        "christmas": output_root / "Christmas",
        "wrongright": output_root / "WrongRight",
        "interview": output_root / "Interview",
        "paragraph": output_root / "Paragraph",
        "hired": output_root / "Hired",
    }[args.type]
    clear_existing_videos(out_dir)
    command = ["--output", str(out_dir)]
    if args.preview:
        command.insert(0, "--preview")
    if args.limit is not None:
        command.extend(["--limit", str(args.limit)])
    if args.tts:
        command.append("--tts")
    run_script(script_map[args.type], *command)
    print(f"\n{args.type.title()} content generated successfully.")


if __name__ == "__main__":
    main()
