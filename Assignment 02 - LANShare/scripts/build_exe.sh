#!/usr/bin/env bash
# Builds dist/LANShare (Linux/macOS) with PyInstaller.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m pip install -q pyinstaller PySide6 psutil
python3 -m PyInstaller --noconfirm --clean --onefile --windowed --name LANShare \
    --exclude-module tkinter --exclude-module matplotlib LANShare.py
echo "Built: $(pwd)/dist/LANShare"
