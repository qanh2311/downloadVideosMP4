#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt

command -v ffmpeg >/dev/null || echo "WARNING: ffmpeg not found. See README.md to install it."

echo "Open http://127.0.0.1:8000  (Ctrl+C to stop)"
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
