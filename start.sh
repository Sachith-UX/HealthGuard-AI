#!/usr/bin/env bash
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || ./install.sh || exit 1
exec .venv/bin/python run.py "$@"
