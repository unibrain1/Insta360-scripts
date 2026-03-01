
#!/bin/bash
# Insta360 Camera Copy Script (refactored)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/insta360_common.sh"


# Trap for cleanup on interruption
trap 'log "$COPY_LOG" "Script interrupted"; exit 130' INT TERM

# Stats for summary
mounted_cameras=()
skipped_cameras=()
total_copied=0
total_skipped=0

output "$COPY_LOG" "${BLUE}========================================${NC}"
output "$COPY_LOG" "${BLUE}Insta360 Camera Copy${NC}"
output "$COPY_LOG" "${BLUE}========================================${NC}"
log "$COPY_LOG" "Starting camera sync"

sync_camera() {
    local camera="$1"
    local SOURCE="/Volumes/$camera"
    local DEST="$BASE_DIR/$camera"
    local copied=0
    local skipped=0

    if [ -d "$SOURCE" ]; then
        osascript -e "display notification \"Camera Sync: $camera mounted.  Start Sync\" with title \"Camera Sync\" "
        output "$COPY_LOG" "${GREEN}Camera $camera is mounted. Starting sync...${NC}"
        log "$COPY_LOG" "$camera is mounted. Starting sync..."
        mkdir -p "$DEST"
        # Run rsync and capture output
        rsync_tmp=$(mktemp)
        # Capture all rsync output to temp file
        rsync -avh --progress --ignore-existing --modify-window=1 \
            --exclude='.DS_Store' --exclude='.Spotlight-V100' --exclude='.Trashes' \
            "$SOURCE/" "$DEST/" | tee "$rsync_tmp"
        # Show all lines except 'Skip existing' on the console
        grep -v "Skip existing" "$rsync_tmp"
        # Append all output (including skipped) to the log
        cat "$rsync_tmp" >> "$COPY_LOG"
        if [ $? -eq 0 ]; then
            output "$COPY_LOG" "${GREEN}Sync completed successfully for $camera${NC}"
            osascript -e "display notification \"Camera Sync: $camera sync complete.\" with title \"Camera Sync\" "
            # Count skipped files (lines containing 'Skip existing')
            skipped=$(grep -c "Skip existing" "$rsync_tmp")
            # Count copied files (lines containing 'to-check=' and not 'Skip existing')
            copied=$(grep -v "Skip existing" "$rsync_tmp" | grep -c "to-check=")
            mounted_cameras+=("$camera")
            total_copied=$((total_copied + copied))
            total_skipped=$((total_skipped + skipped))
        else
            output "$COPY_LOG" "${RED}ERROR: Sync failed for $camera (exit code: $?)${NC}"
            osascript -e "display notification \"Camera Sync: $camera sync FAILED\" with title \"Camera Sync\" "
        fi
        rm -f "$rsync_tmp"
    else
        output "$COPY_LOG" "${YELLOW}$camera not mounted, skipping${NC}"
        log "$COPY_LOG" "$camera not mounted, skipping"
        skipped_cameras+=("$camera")
    fi
}


for camera in "${CAMERAS[@]}"; do
    sync_camera "$camera"
done


# Summary

# Print and log summary so both match
output "$COPY_LOG" "----------------------------------------"
output "$COPY_LOG" "${BLUE}Camera sync completed${NC}"
output "$COPY_LOG" "Summary:"
output "$COPY_LOG" "  Mounted cameras: ${mounted_cameras[*]:-None}"
output "$COPY_LOG" "  Skipped cameras: ${skipped_cameras[*]:-None}"
output "$COPY_LOG" "  Files copied: $total_copied"
output "$COPY_LOG" "  Files skipped: $total_skipped"
