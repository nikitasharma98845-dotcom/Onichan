#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "$ROOT/scripts/python314-env.sh"
export BOT_TOKEN="123456:ABCdefTest"
export MUSIC_ROOM_PUBLIC_URL="https://music.example/music-room/room"
export BASE_PATH=/music-room/
cd "$ROOT/artifacts/music-room/server"
"$PY314_VENV_PY" tests/test_auth.py
"$PY314_VENV_PY" tests/test_manager.py
"$PY314_VENV_PY" tests/test_web.py
"$PY314_VENV_PY" -m unittest discover -s tests -p 'test_behavior_*.py' -v
