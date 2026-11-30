@echo off
rem Runs Bluestar Manager 2 (the Sonic Racing: CrossWorlds manager) from source. Needs Python 3.10+ (python.org).
rem The first run sets up a private environment and downloads PySide6 (Qt), ~150 MB.
rem   run.bat              -> opens the app
rem   run.bat search skins  -> command-line mode (any bluestar command)
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
    echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo First run: setting up, this downloads PySide6 and can take a few minutes...
    %PY% -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
)

if not "%~1"=="" (
    ".venv\Scripts\python.exe" -m bluestar --game crossworlds %*
    goto :eof
)
start "" ".venv\Scripts\pythonw.exe" crossworlds.py
goto :eof

:fail
echo.
echo Setup failed - see the messages above. Check your internet connection and try again.
pause
exit /b 1
