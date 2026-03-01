
#!/bin/bash
# Insta360 Directory Sync Script (refactored)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/insta360_common.sh"

# Trap for cleanup on interruption
trap 'log "$SYNC_LOG" "Script interrupted"; exit 130' INT TERM

output "$SYNC_LOG" "${BLUE}========================================${NC}"
output "$SYNC_LOG" "${BLUE}Insta360 Directory Sync${NC}"
output "$SYNC_LOG" "${BLUE}========================================${NC}"


# Check if destination volume is mounted before proceeding
if [ ! -d "$MEDIA_VOLUME" ]; then
    output "$SYNC_LOG" "${RED}Error: Destination volume is not mounted: $MEDIA_VOLUME${NC}"
    output "$SYNC_LOG" "Please mount the Media volume and try again."
    exit 1
fi

# Check if source directory exists
if [ ! -d "$BASE_DIR" ]; then
    output "$SYNC_LOG" "${RED}Error: Source directory does not exist: $BASE_DIR${NC}"
    exit 1
fi

# Create destination directory if it doesn't exist
if [ ! -d "$MEDIA_DEST" ]; then
    output "$SYNC_LOG" "${YELLOW}Creating destination directory: $MEDIA_DEST${NC}"
    mkdir -p "$MEDIA_DEST"
fi

output "$SYNC_LOG" "Source:      $BASE_DIR"
output "$SYNC_LOG" "Destination: $MEDIA_DEST"
output "$SYNC_LOG" "----------------------------------------"
output "$SYNC_LOG" ""
output "$SYNC_LOG" "Starting sync..."
output "$SYNC_LOG" ""



# Run rsync and capture output to temp file
rsync_tmp=$(mktemp)
rsync -avh --progress --ignore-existing --modify-window=1 \
    --exclude='.DS_Store' --exclude='.Spotlight-V100' --exclude='.Trashes' \
    "$BASE_DIR/" "$MEDIA_DEST/" | tee "$rsync_tmp" 2>&1
sync_status=$?
# Append all rsync details to the log file
cat "$rsync_tmp" >> "$SYNC_LOG"
echo "----------------------------------------" >> "$SYNC_LOG"

# Only show summary and status on the console (via output)
if [ $sync_status -eq 0 ]; then
    # Count skipped files (lines containing 'Skip existing')
    skipped=$(grep -c "Skip existing" "$rsync_tmp")
    # Count copied files (lines containing 'to-check=' and not 'Skip existing')
    copied=$(grep -v "Skip existing" "$rsync_tmp" | grep -c "to-check=")
    output "$SYNC_LOG" "${GREEN}✓ Sync completed successfully!${NC}"
    output "$SYNC_LOG" "Summary:"
    output "$SYNC_LOG" "  Files copied: $copied"
    output "$SYNC_LOG" "  Files skipped: $skipped"
    log "$SYNC_LOG" "Summary: Copied: $copied, Skipped: $skipped"
else
    output "$SYNC_LOG" "${RED}✗ Sync failed with errors.${NC}"
    exit 1
fi
output "$SYNC_LOG" "${BLUE}========================================${NC}"
rm -f "$rsync_tmp"
