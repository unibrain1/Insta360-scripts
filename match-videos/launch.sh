#!/bin/bash
# Start the match app (if it is not running) and open it in Chrome.
# Usage: launch.sh [--no-open]
#        launch.sh --stop      Stop the match app.
HERE="$(cd "$(dirname "$0")" && pwd)"
PORT=8765
PY=/opt/homebrew/Cellar/openai-whisper/20250625_8/libexec/bin/python
if [ "$1" = "--stop" ]; then
    # Find the server by its port. Stop it only when it is the match app.
    pids=$(lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null)
    if [ -z "$pids" ]; then
        echo "The match app is not running."
        exit 0
    fi
    for pid in $pids; do
        if ps -o command= -p "$pid" | grep -q "matchapp/server.py"; then
            kill "$pid"
            for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
            if kill -0 "$pid" 2>/dev/null; then echo "The match app (PID $pid) did not stop."; exit 1; fi
            echo "The match app stopped."
        else
            echo "Port $PORT is in use by another program (PID $pid). Not stopped."
            exit 1
        fi
    done
    exit 0
fi
if ! curl -fs "http://127.0.0.1:$PORT/" >/dev/null 2>&1; then
    mkdir -p "$HERE/../../edited/_app"
    nohup "$PY" "$HERE/matchapp/server.py" --port "$PORT" >>"$HERE/../../edited/_app/server.log" 2>&1 &
    for _ in $(seq 1 30); do
        curl -fs "http://127.0.0.1:$PORT/" >/dev/null 2>&1 && break
        sleep 0.3
    done
fi
# One window: the extension shows this app in the side panel next to PractiScore.
# Click the "Match videos" extension icon to open the panel.
if [ "$1" != "--no-open" ]; then
    # "open -a" starts Chrome when it is closed. The side panel needs one click: Chrome does not let a script open it.
    open -a "Google Chrome" "https://practiscore.com/"
    osascript -e 'display notification "Click the M icon in Chrome to open the panel." with title "Match videos"' >/dev/null 2>&1
fi
