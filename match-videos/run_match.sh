#!/bin/bash
# Process one folder of clips as a match (any folder).
# Usage: run_match.sh "/path/to/folder"
HERE="$(cd "$(dirname "$0")" && pwd)"
[ -d "$1" ] || { echo "Usage: run_match.sh FOLDER"; exit 1; }
"$HERE/launch.sh" --no-open
TOKEN="$(cat "$HERE/../../edited/_app/token")"
FOLDER="$(cd "$1" && pwd)"
curl -fs -X POST -H "X-Token: $TOKEN" -H "Content-Type: application/json" \
    -d "$(python3 -c 'import json,sys; print(json.dumps({"path": sys.argv[1]}))' "$FOLDER")" \
    "http://127.0.0.1:8765/api/folder/add"
echo
open -a "Google Chrome" "https://practiscore.com/"
