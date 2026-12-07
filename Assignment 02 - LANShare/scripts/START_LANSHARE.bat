@echo off
REM Double-click to open LANShare (installs PySide6 + psutil the first time).
cd /d "%~dp0.."
where python >nul 2>&1 || (echo Python not found. Install Python 3.9+ from python.org and tick "Add to PATH". & pause & exit /b 1)
python -c "import PySide6" >nul 2>&1 || (
    echo Installing PySide6 and psutil (needs internet once^)...
    python -m pip install --disable-pip-version-check PySide6 psutil || (echo Install failed. & pause & exit /b 1)
)
start "" pythonw LANShare.py
