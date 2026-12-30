#!/usr/bin/env bash
# Installs HealthGuard AI on macOS or Linux, inside this folder only.
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 is needed first: https://www.python.org/downloads/"; exit 1; }
echo "1/3 Preparing the installer"
python3 -m venv .tools || { echo "On Ubuntu or Debian, run: sudo apt install python3-venv"; exit 1; }
.tools/bin/python -m pip install --quiet uv
echo "2/3 Setting up Python 3.12"
.tools/bin/uv venv --quiet --allow-existing --python 3.12 .venv
echo "3/3 Downloading the AI libraries (about 300 MB)"
.tools/bin/uv pip install --python .venv/bin/python -r requirements.txt
echo
echo "Done. Start it with:  ./start.sh"
