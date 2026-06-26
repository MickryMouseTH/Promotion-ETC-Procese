#!/usr/bin/env bash
#
# build.sh - Build a standalone executable for Promotion-ETC-Procese (Linux/macOS).
#
# Usage:
#   ./build.sh
#
# Output:
#   dist/Promotion-ETC-Procese   (single-file executable)
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

APP_NAME="Promotion-ETC-Procese"
ENTRY="Promotion-ETC-Procese.py"
VENV_DIR=".venv"

echo "==> Using project directory: $SCRIPT_DIR"

# 1) Create / reuse a virtual environment
if [ ! -d "$VENV_DIR" ]; then
    echo "==> Creating virtual environment ($VENV_DIR)"
    python3 -m venv "$VENV_DIR"
fi
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

# 2) Install runtime dependencies + PyInstaller
echo "==> Installing dependencies"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pyinstaller

# 3) Build a single-file executable
echo "==> Building executable with PyInstaller"
pyinstaller --noconfirm --clean --onefile \
    --name "$APP_NAME" \
    --hidden-import pyodbc \
    --hidden-import cryptography \
    "$ENTRY"

echo ""
echo "==> Build complete: dist/$APP_NAME"
echo "    Place ${APP_NAME}_config.json (and ${APP_NAME}.key if used) next to the executable before running."
