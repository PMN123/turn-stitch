#!/bin/sh
# Double-click on macOS, or pass --build-only OUTPUT.html to skip opening a browser.
set -eu
root=$(CDPATH= cd -P "$(dirname "$0")" && pwd)
if [ "$#" -eq 0 ]; then
    output=$(mktemp -d "${TMPDIR:-/tmp}/turn-stitch.XXXXXXXX")/studio.html
elif [ "$#" -eq 2 ] && [ "$1" = "--build-only" ]; then
    output=$2
else
    echo "Usage: ./demo.command [--build-only OUTPUT.html]" >&2
    exit 2
fi

# Finder's default PATH can omit Homebrew.
if [ -z "${PYTHON:-}" ]; then
    for candidate in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
        if "$candidate" -B -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
            PYTHON=$candidate
            break
        fi
    done
fi
: "${PYTHON:?Set PYTHON to a Python 3.10+ executable}"
"$PYTHON" -B "$root/turn_stitch.py" "$root/examples/studio/whisper.json" \
    "$root/examples/studio/speakers.json" --review "$output"
printf '%s\n' "$output"
if [ "$#" -eq 0 ] && [ "$(uname -s)" = Darwin ]; then
    /usr/bin/open "$output"
fi
