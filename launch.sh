#!/bin/bash
# Start the match app (if it is not running) and open it in Chrome.
# Usage: launch.sh [--no-open]
HERE="$(cd "$(dirname "$0")" && pwd)"
PORT=8765
PY=/opt/homebrew/Cellar/openai-whisper/20250625_8/libexec/bin/python
if ! curl -fs "http://127.0.0.1:$PORT/" >/dev/null 2>&1; then
    mkdir -p "$HERE/../edited/_app"
    nohup "$PY" "$HERE/matchapp/server.py" --port "$PORT" >>"$HERE/../edited/_app/server.log" 2>&1 &
    for _ in $(seq 1 30); do
        curl -fs "http://127.0.0.1:$PORT/" >/dev/null 2>&1 && break
        sleep 0.3
    done
fi
# One window: the extension shows this app in the side panel next to PractiScore.
# Click the "Match videos" extension icon to open the panel.
[ "$1" = "--no-open" ] || open -a "Google Chrome" "https://practiscore.com/"
