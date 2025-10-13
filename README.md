# Insta360 Workflow Scripts

This repository contains workflow automation scripts for managing Insta360 camera files on macOS. Only the `scripts` directory is tracked in this repository. Log files are excluded from source control.

## Scripts Overview

- **copy_cameras.sh**: Copies files from mounted Insta360 cameras to the working directory.
- **organize_by_date.sh**: Organizes copied files into date-based folders.
- **sync_to_media.sh**: Syncs the organized files to an external media volume.
- **insta360_workflow.sh**: Driver script that runs the above scripts in sequence, stopping on error.
- **insta360_common.sh**: Shared functions and configuration for all scripts.

## Usage

1. Make sure your cameras and media volume are mounted.
2. Run the workflow:
   ```sh
   ./insta360_workflow.sh
   ```
3. Check the log files for details (not tracked in git).

## Notes
- Only the `scripts` directory is in version control.
- Log files (`*.log`) are excluded via `.gitignore`.
- Scripts are designed for macOS and may require minor adjustments for Linux.

---

© 2025 unibrain1. All rights reserved.
