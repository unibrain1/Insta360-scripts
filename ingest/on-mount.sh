#!/bin/bash
# Called by launchd (StartOnMount) each time any volume mounts.
# Opens ingest.sh in a Terminal window when a camera is mounted.
# Installed via ~/Library/LaunchAgents/com.local.insta360-ingest.plist

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INGEST="$SCRIPT_DIR/ingest.sh"
LOG="$SCRIPT_DIR/ingest.log"
# Mounts already handled, one "camera:/dev/node:ctime" per line. The device
# node is recreated each time the camera is plugged in, so its ctime marks one
# connection (the st_dev id does not — it repeats across replugs). Each
# connection opens one window only — later mounts (Media drive, NAS) do not.
STATE="${TMPDIR:-/tmp}/insta360-ingest.handled"

CAMERAS=("INSTA360X4" "Insta360GO3" "Insta360GO2")
# ingest.local.sh can change CAMERAS (see ingest.local.example.sh).
[[ -f "$SCRIPT_DIR/ingest.local.sh" ]] && source "$SCRIPT_DIR/ingest.local.sh"

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "[on-mount] $*" >> "$LOG"; }

# DCIM can show up a moment after the volume mounts.
sleep 3

touch "$STATE"
new=()
current=()
for cam in "${CAMERAS[@]}"; do
    [[ -d "/Volumes/$cam/DCIM/Camera01" ]] || continue
    dev=$(df "/Volumes/$cam" | awk 'NR==2 {print $1}')
    key="$cam:$dev:$(stat -f %c "$dev")"
    current+=("$key")
    grep -qxF "$key" "$STATE" || new+=("$cam")
done

# Forget cameras that are no longer mounted.
printf '%s\n' "${current[@]}" | grep -v '^$' > "$STATE"

[[ ${#new[@]} -eq 0 ]] && exit 0

if pgrep -f "$INGEST" >/dev/null; then
    log "Camera mounted (${new[*]}), ingest already running — not started"
    exit 0
fi

log "Camera mounted (${new[*]}), opening ingest in Terminal"
open -a Terminal "$INGEST"
