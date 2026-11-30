@echo off
rem Builds Bluestar Manager 2 (Sonic Racing: CrossWorlds) -> dist\BluestarManager2.exe
rem ...presented as an install onto a Miles Electric (tools\pad.py draws the device and does the talking).
rem   build.bat            the app
rem   build.bat cli        also the command line (dist\bluestar.exe)
rem   build.bat notest     skip the tests
rem   build.bat plain      no animations (also automatic when the output is redirected)
rem The full log of every step is kept in build\pad.log.
rem Needs Python 3.10+ (python.org).
setlocal
cd /d "%~dp0"
title Miles Electric - installing Bluestar Manager 2

set "WANT_CLI="
set "SKIP_TESTS="
for %%A in (%*) do (
    if /I "%%A"=="cli" set "WANT_CLI=1"
    if /I "%%A"=="notest" set "SKIP_TESTS=1"
    if /I "%%A"=="plain" set "PAD=plain"
)

set "PY="
set "PYVER="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
    echo.
    echo   MILES ELECTRIC  //  PAD-OS
    echo   PAD ^> Radar sweep complete... no Python anywhere. Not even a little one.
    echo   PAD ^> Install Python 3.10 or newer from https://www.python.org/downloads/
    echo          and tick "Add python.exe to PATH" during setup. Then run me again!
    echo.
    pause
    exit /b 1
)
for /f "delims=" %%V in ('%PY% -c "import platform; print(platform.python_version())"') do set "PYVER=%%V"

set "PAD_PY=%PY%"
%PAD_PY% tools\pad.py boot
%PAD_PY% tools\pad.py scan "Python %PYVER%"

if not exist ".venv\Scripts\python.exe" (
    %PAD_PY% tools\pad.py run venv 1/4 "Building the workbench (.venv)" -- %PY% -m venv .venv || goto :fail
) else (
    %PAD_PY% tools\pad.py run venv 1/4 "Workbench already set up" -- %PY% -c "pass" || goto :fail
)
set "VPY=.venv\Scripts\python.exe"

%VPY% tools\pad.py run deps 2/4 "Fetching parts: PySide6, PyInstaller" -- %VPY% -m pip install --upgrade pip -r requirements.txt pyinstaller || goto :fail

if defined SKIP_TESTS (
    %VPY% tools\pad.py say tests
    echo   [3/4] Pre-flight checks skipped ^(notest^). Living dangerously!
    echo.
) else (
    %VPY% tools\pad.py run tests 3/4 "Pre-flight checks (tests)" -- %VPY% tools\run_tests.py || goto :fail
)

%VPY% tools\pad.py run build 4/4 "Installing Bluestar Manager 2 onto the PAD" -- %VPY% -m PyInstaller --noconfirm --clean --onefile --windowed --name BluestarManager2 --collect-submodules bluestar --collect-submodules rrd_widgets --collect-submodules qt_material_icons --add-data "bluestar\ui\icons;bluestar\ui\icons" --add-data "bluestar\ui\fonts;bluestar\ui\fonts" --add-data "bluestar\ui\assets;bluestar\ui\assets" --icon "bluestar\ui\assets\app_icon.ico" --hidden-import py7zr --hidden-import PySide6.QtMultimedia --hidden-import PySide6.QtWebEngineWidgets crossworlds.py || goto :fail

if defined WANT_CLI (
    %VPY% tools\pad.py run cli +1 "Command-line sidekick (bluestar.exe)" -- %VPY% -m PyInstaller --noconfirm --onefile --console --name bluestar --icon "bluestar\ui\assets\app_icon.ico" --collect-submodules bluestar --hidden-import py7zr --exclude-module PySide6 crossworlds_cli.py || goto :fail
    %VPY% tools\pad.py done "dist\BluestarManager2.exe" "dist\bluestar.exe"
) else (
    %VPY% tools\pad.py done "dist\BluestarManager2.exe"
)
pause
exit /b 0

:fail
%PAD_PY% tools\pad.py fail
echo   Build failed - see the messages above, or the full log in build\pad.log.
pause
exit /b 1
