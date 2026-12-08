import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "Scripts"


def create_logger(log_dir: Path) -> tuple[logging.Logger, Path]:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"daily_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.log"
    logger = logging.getLogger(log_path.stem)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)
    return logger, log_path


def run_command(logger: logging.Logger, command: list[str], cwd: Path, env: dict[str, str]) -> int:
    logger.info("Starting: %s", subprocess.list2cmdline(command))
    try:
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError:
        logger.exception("Could not start command")
        return 127

    if process.stdout is not None:
        for line in process.stdout:
            logger.info("%s", line.rstrip("\r\n"))
        process.stdout.close()

    return_code = process.wait()
    if return_code:
        logger.error("Command exited with code %s", return_code)
    else:
        logger.info("Command finished successfully")
    return return_code


def main() -> int:
    logger, log_path = create_logger(PROJECT_ROOT / "logs")
    logger.info("Daily workflow started; log file: %s", log_path)

    content_python = Path(sys.executable)
    if not content_python.is_file():
        logger.error("Content project Python environment not found: %s", content_python)
        return 1

    env = os.environ.copy()
    raqm_bin = Path(env.get("MSYS2_UCRT64_BIN", r"C:\msys64\ucrt64\bin"))
    if (raqm_bin / "libfribidi-0.dll").is_file():
        env["PATH"] = str(raqm_bin) + os.pathsep + env.get("PATH", "")
        os.environ["PATH"] = env["PATH"]
    env["PYTHONIOENCODING"] = "utf-8"
    env["SCHEDULE_SOURCE"] = "sheets"
    env["VIDEO_DIR"] = "videos"
    env["TIMEZONE"] = "Asia/Kolkata"

    from PIL import features

    raqm_enabled = features.check("raqm")
    logger.info("Pillow RAQM: %s", raqm_enabled)
    if not raqm_enabled:
        logger.error(
            "Pillow RAQM is unavailable. Ensure MSYS2 UCRT64 contains libfribidi-0.dll "
            "and MSYS2_UCRT64_BIN points to that directory."
        )
        return 1

    scheduler_dir_value = env.get("VIDEO_SCHEDULER_DIR")
    scheduler_root = (
        Path(scheduler_dir_value).expanduser().resolve()
        if scheduler_dir_value
        else PROJECT_ROOT.parent / "video-scheduler"
    )
    scheduler_python = scheduler_root / ".venv" / "Scripts" / "python.exe"
    if not scheduler_python.is_file():
        logger.error("Video scheduler Python environment not found: %s", scheduler_python)
        logger.error("Set VIDEO_SCHEDULER_DIR if the scheduler project is not next to this folder.")
        return 1
    if not (scheduler_root / "video_scheduler" / "__main__.py").is_file():
        logger.error("Video scheduler package not found under: %s", scheduler_root)
        return 1

    def run(python: Path, *args: str, cwd: Path = PROJECT_ROOT) -> bool:
        return run_command(logger, [str(python), *args], cwd, env) == 0

    if not run(content_python, str(SCRIPTS_DIR / "sync_google_sheets.py"), "--type", "all", "--exclude-diwali"):
        logger.error("Daily workflow stopped during Google Sheets sync.")
        return 1

    if env.get("DAILY_DRY_RUN", "").strip().lower() == "1":
        if not run(content_python, str(SCRIPTS_DIR / "run_all.py"), "all", "--skip-sync", "--tts"):
            logger.error("Daily dry run stopped during content generation.")
            return 1
        if not run(content_python, str(SCRIPTS_DIR / "make_schedule_rows.py"), "--dry-run"):
            logger.error("Daily dry run stopped while planning scheduler rows.")
            return 1
        logger.info("Dry run complete: no source statuses or scheduler rows were written; nothing was uploaded.")
        return 0

    if not run(
        scheduler_python,
        str(SCRIPTS_DIR / "update_content_sheet_status.py"),
        "--scheduler-dir",
        str(scheduler_root),
    ):
        logger.error("Daily workflow stopped while updating source-sheet statuses.")
        return 1

    if not run(content_python, str(SCRIPTS_DIR / "run_all.py"), "all", "--skip-sync", "--tts"):
        logger.error("Daily workflow stopped during content generation.")
        return 1

    if not run(
        content_python,
        str(SCRIPTS_DIR / "make_schedule_rows.py"),
        "--videoscheduler-dir",
        str(scheduler_root),
        "--push-to-sheet",
    ):
        logger.error("Daily workflow stopped while adding scheduler rows.")
        return 1

    if not run(scheduler_python, "-m", "video_scheduler", "run", "--dry-run", cwd=scheduler_root):
        logger.error("Scheduler dry-run reported an error.")
        return 1

    if env.get("RUN_VIDEO_SCHEDULER", "").strip() == "1":
        logger.info("Live publishing enabled by RUN_VIDEO_SCHEDULER=1.")
        if not run(scheduler_python, "-m", "video_scheduler", "run", cwd=scheduler_root):
            logger.error("Live publishing ended with an error; see scheduler status and history.")
            return 1
    else:
        logger.warning(
            "Live publishing was not run. The schedule dry-run above does not upload videos; "
            "set RUN_VIDEO_SCHEDULER=1 to publish."
        )

    logger.info("Daily content and scheduler handoff completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
