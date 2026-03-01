#!/bin/bash
# Insta360 Workflow Driver Script
# Runs: copy_cameras.sh -> organize_by_date.sh -> sync_to_media.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

set -e

# Step 1: Copy from cameras
"$SCRIPT_DIR/copy_cameras.sh"
status=$?
if [ $status -ne 0 ]; then
	echo "----------------------------------------"
	echo "copy_cameras.sh failed (exit code $status). Aborting workflow."
	exit $status
fi
echo "----------------------------------------"

# Step 2: Organize by date
"$SCRIPT_DIR/organize_by_date.sh"
status=$?
if [ $status -ne 0 ]; then
	echo "----------------------------------------"
	echo "organize_by_date.sh failed (exit code $status). Aborting workflow."
	exit $status
fi
echo "----------------------------------------"

# Step 3: Sync to media
"$SCRIPT_DIR/sync_to_media.sh"
status=$?
if [ $status -ne 0 ]; then
	echo "----------------------------------------"
	echo "sync_to_media.sh failed (exit code $status). Aborting workflow."
	exit $status
fi
echo "----------------------------------------"

echo "All steps completed successfully."
read -p "Press ENTER to resume ..."