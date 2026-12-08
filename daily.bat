@echo off
setlocal

set "CE=%~dp0"
set "CE_PYTHON=%CE%.venv\Scripts\python.exe"

if not exist "%CE_PYTHON%" (
    echo ERROR: Content project Python environment not found: %CE_PYTHON%
    exit /b 1
)

"%CE_PYTHON%" "%CE%Scripts\daily_workflow.py"
set "RESULT=%ERRORLEVEL%"
exit /b %RESULT%
