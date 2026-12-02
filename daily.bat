@echo off
setlocal

set "CE=%~dp0"
if defined VIDEO_SCHEDULER_DIR (
    for %%I in ("%VIDEO_SCHEDULER_DIR%") do set "VS=%%~fI"
) else (
    for %%I in ("%CE%..\video-scheduler") do set "VS=%%~fI"
)

set "CE_PYTHON=%CE%.venv\Scripts\python.exe"
set "VS_PYTHON=%VS%\.venv\Scripts\python.exe"

if not exist "%CE_PYTHON%" (
    echo ERROR: Content project Python environment not found: %CE_PYTHON%
    exit /b 1
)
if not exist "%VS_PYTHON%" (
    echo ERROR: Video scheduler Python environment not found: %VS_PYTHON%
    echo Set VIDEO_SCHEDULER_DIR if the scheduler project is not next to this folder.
    exit /b 1
)
if not exist "%VS%\video_scheduler\__main__.py" (
    echo ERROR: Video scheduler package not found under: %VS%
    exit /b 1
)

cd /d "%CE%" || goto :err
"%CE_PYTHON%" Scripts\sync_google_sheets.py --type all --exclude-diwali || goto :err

set "SCHEDULE_SOURCE=sheets"
set "VIDEO_DIR=videos"
set "TIMEZONE=Asia/Kolkata"

if /I "%DAILY_DRY_RUN%"=="1" (
    "%CE_PYTHON%" Scripts\run_all.py all --skip-sync --tts || goto :err
    "%VS_PYTHON%" "%CE%Scripts\make_schedule_rows.py" --dry-run || goto :err
    echo DAILY_DRY_RUN=1: no source statuses or scheduler rows were written; no videos were uploaded.
    exit /b 0
)

"%VS_PYTHON%" "%CE%Scripts\update_content_sheet_status.py" --scheduler-dir "%VS%" || goto :err
"%CE_PYTHON%" Scripts\run_all.py all --skip-sync --tts || goto :err
"%VS_PYTHON%" "%CE%Scripts\make_schedule_rows.py" --videoscheduler-dir "%VS%" --push-to-sheet || goto :err
cd /d "%VS%" || goto :err
"%VS_PYTHON%" -m video_scheduler run --dry-run || goto :err

echo.
echo Rows are in the scheduler Google Sheet. Run "python -m video_scheduler run" from this folder to publish.
if /I "%RUN_VIDEO_SCHEDULER%"=="1" (
    echo RUN_VIDEO_SCHEDULER=1: starting live publishing...
    "%VS_PYTHON%" -m video_scheduler run || goto :err
)

echo Daily content and scheduler handoff completed.
exit /b 0

:err
echo Workflow stopped. Check the error above before running it again.
exit /b 1
