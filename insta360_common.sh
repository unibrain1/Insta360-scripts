#!/bin/bash
# Common settings and functions for Insta360 scripts

# Base directories
BASE_DIR="/Users/USER/Movies/Insta360"
MEDIA_VOLUME="/Volumes/Media"
MEDIA_DEST="$MEDIA_VOLUME/Insta360"

# Camera names
CAMERAS=("INSTA360X4" "Insta360GO3")

# Source directories for each camera
GO3_SOURCE="$BASE_DIR/Insta360GO3/DCIM/Camera01"
X4_SOURCE="$BASE_DIR/INSTA360X4/DCIM/Camera01"

# By-date target directory
BY_DATE_DIR="$BASE_DIR/by_date"

# Log files
COPY_LOG="$BASE_DIR/scripts/copy_cameras.log"
ORG_LOG="$BASE_DIR/scripts/organize_by_date.log"
SYNC_LOG="$BASE_DIR/scripts/sync_to_media.log"

# Color codes for output (if terminal supports it)
if [[ -t 1 ]]; then
    RED='\033[0;31m'
    GREEN='\033[0;32m'
    YELLOW='\033[1;33m'
    BLUE='\033[0;34m'
    NC='\033[0m'
else
    RED=''
    GREEN=''
    YELLOW=''
    BLUE=''
    NC=''
fi

# Standard log function
log() {
    local logfile="$1"
    shift
    echo "$(date '+%Y-%m-%d %H:%M:%S') $@" >> "$logfile"
}

# Standard output function (to terminal and log, strips color for log)
output() {
    local logfile="$1"
    shift
    # Print to terminal with color codes
    if [[ -t 1 ]]; then
        printf "%b\n" "$@"
    fi
    # Strip color codes and -e from log file
    local plain_text=$(echo -e "$@" | sed $'s/\\x1b\[[0-9;]*m//g; s/\\033\[[0-9;]*m//g; s/^-e //')
    log "$logfile" "$plain_text"
}
