#!/bin/sh
# Shared by the demo scripts: resolve the compoundops launcher.
# $COMPOUNDOPS wins, then a compoundops on PATH, then `python3 -m compoundops`
# (pip --user and venv installs are often not on PATH).
if [ -n "${COMPOUNDOPS:-}" ]; then COPS=$COMPOUNDOPS
elif command -v compoundops >/dev/null 2>&1; then COPS=compoundops
else COPS="python3 -m compoundops"
fi
