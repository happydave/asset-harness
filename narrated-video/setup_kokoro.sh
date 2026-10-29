#!/usr/bin/env bash
# Build narrated-video/.venv for the kokoro-local voice: CPU torch, then Kokoro.
# Weights and spaCy's English model land in narrated-video/models/ on first synthesis (HF_HOME).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python3 -m venv "$here/.venv"
"$here/.venv/bin/pip" install --no-cache-dir -q --upgrade pip
"$here/.venv/bin/pip" install --no-cache-dir -q torch --index-url https://download.pytorch.org/whl/cpu
"$here/.venv/bin/pip" install --no-cache-dir -q kokoro soundfile
echo "built $here/.venv"
