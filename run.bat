@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto :error
)
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :error

where ffmpeg >nul 2>nul || echo WARNING: ffmpeg not found. Install it with: winget install Gyan.FFmpeg

echo Open http://127.0.0.1:8000  (Ctrl+C to stop)
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
if errorlevel 1 goto :error
exit /b 0

:error
echo Something went wrong. Check the messages above.
pause
exit /b 1
