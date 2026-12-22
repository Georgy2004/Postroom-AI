@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
)
if not exist ".venv\Scripts\python.exe" goto fail
".venv\Scripts\python.exe" -c "import sys;sys.exit(sys.version_info < (3,11))"
if errorlevel 1 goto fail
if not exist ".venv\postroom-ready" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto fail
    echo installed > ".venv\postroom-ready"
)
if not exist ".env" copy /y ".env.example" ".env" >nul
".venv\Scripts\python.exe" app_ui.py --open
if errorlevel 1 goto fail
exit /b 0
:fail
echo Check that Python 3.11 or newer is installed and review any errors above.
echo The first installation needs an internet connection.
pause
exit /b 1
