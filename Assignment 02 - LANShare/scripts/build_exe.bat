@echo off
REM Builds dist\LANShare.exe (one file, no console window) with PyInstaller.
REM The .exe runs on a PC that has no Python installed.
cd /d "%~dp0.."
python -m pip install --disable-pip-version-check -q pyinstaller PySide6 psutil || (echo pip failed & pause & exit /b 1)
python -m PyInstaller --noconfirm --clean --onefile --windowed --name LANShare ^
    --exclude-module tkinter --exclude-module matplotlib LANShare.py || (echo Build failed & pause & exit /b 1)
echo.
echo Built: %CD%\dist\LANShare.exe   - copy it to both PCs and double-click.
pause
