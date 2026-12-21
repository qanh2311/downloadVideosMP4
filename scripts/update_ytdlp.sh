#!/usr/bin/env bash
set -euo pipefail

python -m pip install --upgrade yt-dlp
echo "Updated yt-dlp to:"
python -c "import yt_dlp; print(yt_dlp.version.__version__)"
