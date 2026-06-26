@echo off
REM build.bat - Build a standalone executable for Promotion-ETC-Procese (Windows).
REM
REM Usage:
REM   build.bat
REM
REM Output:
REM   dist\Promotion-ETC-Procese.exe

setlocal enabledelayedexpansion
cd /d "%~dp0"

set "APP_NAME=Promotion-ETC-Procese"
set "ENTRY=Promotion-ETC-Procese.py"
set "VENV_DIR=.venv"

echo ==^> Using project directory: %cd%

REM 1) Create / reuse a virtual environment
if not exist "%VENV_DIR%" (
    echo ==^> Creating virtual environment ^(%VENV_DIR%^)
    python -m venv "%VENV_DIR%"
)
call "%VENV_DIR%\Scripts\activate.bat"

REM 2) Install runtime dependencies + PyInstaller
echo ==^> Installing dependencies
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pyinstaller

REM 3) Build a single-file executable
echo ==^> Building executable with PyInstaller
pyinstaller --noconfirm --clean --onefile ^
    --name "%APP_NAME%" ^
    --hidden-import pyodbc ^
    --hidden-import cryptography ^
    "%ENTRY%"

echo.
echo ==^> Build complete: dist\%APP_NAME%.exe
echo     Place %APP_NAME%_config.json ^(and %APP_NAME%.key if used^) next to the executable before running.

endlocal
