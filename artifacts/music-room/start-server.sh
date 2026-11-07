#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# Use the project's existing Python 3.14 environment, not a second bot runtime.
source "$ROOT/scripts/python314-env.sh"
if [ ! -x "$PY314_VENV_PY" ]; then
  echo "Music Room needs the project Python runtime. Run scripts/setup-python314.sh." >&2
  exit 1
fi
cd "$ROOT/artifacts/music-room/server"
exec "$PY314_VENV_PY" main.py
