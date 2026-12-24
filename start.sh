#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
    echo "MyTube needs Python 3.10 or newer with venv and pip." >&2
    exit 1
fi
exec python3 -I launcher.py "$@"
