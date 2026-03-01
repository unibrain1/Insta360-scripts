#!/bin/bash
# Insta360 Organize by Date Script (refactored)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/insta360_common.sh"

# File exclusion patterns
EXCLUDE_PATTERNS='.*|Thumbs.db|*.lrv|*.thm|desktop.ini'

# Predefined subtitle options for new date folders
SUBTITLE_OPTIONS=(
    "Club A"
    "Club B"
    "Club C"
    "Donald Indoor"
    "Club D"
    "Other"
)

# Arrays to store subtitle mappings (date and subtitle in parallel arrays)
declare -a DATE_LIST=()
declare -a SUBTITLE_LIST=()

# Function to store a subtitle for a date
store_subtitle() {
    local file_date="$1"
    local subtitle="$2"
    DATE_LIST+=("$file_date")
    SUBTITLE_LIST+=("$subtitle")
}

# Function to retrieve a subtitle for a date
get_subtitle() {
    local file_date="$1"
    for i in "${!DATE_LIST[@]}"; do
        if [ "${DATE_LIST[$i]}" = "$file_date" ]; then
            echo "${SUBTITLE_LIST[$i]}"
            return 0
        fi
    done
    return 1
}

# Function to prompt user for a folder subtitle
prompt_for_subtitle() {
    local file_date="$1"
    
    output "$ORG_LOG" ""
    output "$ORG_LOG" "${BLUE}New date folder: $file_date${NC}"
    output "$ORG_LOG" "Select a subtitle for the folder name:"
    output "$ORG_LOG" ""
    
    for i in "${!SUBTITLE_OPTIONS[@]}"; do
        output "$ORG_LOG" "$((i+1)). ${SUBTITLE_OPTIONS[$i]}"
    done
    
    output "$ORG_LOG" ""
    
    local choice=""
    while [ -z "$choice" ]; do
        read -p "Enter choice (1-${#SUBTITLE_OPTIONS[@]}): " choice < /dev/tty
        
        if ! [[ "$choice" =~ ^[0-9]+$ ]] || [ "$choice" -lt 1 ] || [ "$choice" -gt ${#SUBTITLE_OPTIONS[@]} ]; then
            output "$ORG_LOG" "${RED}Invalid choice. Please enter a number between 1 and ${#SUBTITLE_OPTIONS[@]}.${NC}"
            choice=""
            continue
        fi
    done
    
    local selected="${SUBTITLE_OPTIONS[$((choice-1))]}"
    
    if [ "$selected" = "Other" ]; then
        local custom_text=""
        while [ -z "$custom_text" ]; do
            read -p "Enter custom subtitle: " custom_text < /dev/tty
            if [ -z "$custom_text" ]; then
                output "$ORG_LOG" "${RED}Subtitle cannot be empty. Please try again.${NC}"
            fi
        done
        selected="$custom_text"
    fi
    
    store_subtitle "$file_date" "$selected"
}


# Parse command line arguments
DRY_RUN=false
if [[ "$1" == "--dry-run" ]]; then
    DRY_RUN=true
fi



# Trap for cleanup on interruption
trap 'log "$ORG_LOG" "Script interrupted"; exit 130' INT TERM

# Validate required commands
for cmd in stat find cp date; do
    if ! command -v "$cmd" &> /dev/null; then
        output "$ORG_LOG" "${RED}Error: Required command '$cmd' not found${NC}"
        log "$ORG_LOG" "Required command '$cmd' not found"
        exit 1
    fi


log "$ORG_LOG" "Script started $([ "$DRY_RUN" = true ] && echo "[DRY RUN MODE]")"


# Collect available source directories
declare -a SOURCE_DIRS=()
declare -a CAMERA_NAMES=()

if [ -d "$GO3_SOURCE" ]; then
    SOURCE_DIRS+=("$GO3_SOURCE")
    CAMERA_NAMES+=("Insta360 GO3")
else
    output "$ORG_LOG" "${YELLOW}Warning: Source directory '$GO3_SOURCE' does not exist, skipping${NC}"
    log "$ORG_LOG" "Source directory '$GO3_SOURCE' does not exist, skipping"
fi

if [ -d "$X4_SOURCE" ]; then
    SOURCE_DIRS+=("$X4_SOURCE")
    CAMERA_NAMES+=("Insta360 X4")
else
    output "$ORG_LOG" "${YELLOW}Warning: Source directory '$X4_SOURCE' does not exist, skipping${NC}"
    log "$ORG_LOG" "Source directory '$X4_SOURCE' does not exist, skipping"
fi

# Exit if no source directories available
if [ ${#SOURCE_DIRS[@]} -eq 0 ]; then
    output "$ORG_LOG" "${RED}Error: No source directories available${NC}"
    log "$ORG_LOG" "No source directories available"
    exit 1
fi

# Create target base directory if it doesn't exist
if [ ! -d "$BY_DATE_DIR" ]; then
    output "$ORG_LOG" "${YELLOW}Creating target base directory: $BY_DATE_DIR${NC}"
    log "$ORG_LOG" "Creating target base directory: $BY_DATE_DIR"
    mkdir -p "$BY_DATE_DIR" || {
        output "$ORG_LOG" "${RED}Error: Failed to create target directory${NC}"
        log "$ORG_LOG" "Failed to create target directory: $BY_DATE_DIR"
        exit 1
    }
fi

# Stats for summary
sources_processed=()
total_copied=0
total_skipped=0
total_errors=0

done

output "$ORG_LOG" "${BLUE}========================================${NC}"
output "$ORG_LOG" "${BLUE}Insta360 Organize by Date${NC}"
output "$ORG_LOG" "${BLUE}========================================${NC}"
output "$ORG_LOG" "Starting file organization from Insta360 cameras..."
[ "$DRY_RUN" = true ] && output "$ORG_LOG" "${YELLOW}[DRY RUN MODE - No files will be copied]${NC}"
for i in "${!SOURCE_DIRS[@]}"; do
    output "$ORG_LOG" "Source $((i+1)): ${SOURCE_DIRS[$i]} (${CAMERA_NAMES[$i]})"
done
output "$ORG_LOG" "Target: $BY_DATE_DIR/YYYY-MM-DD - <subtitle>/"
output "$ORG_LOG" "----------------------------------------"

# First pass: collect all unique new dates that need subtitles
output "$ORG_LOG" "${BLUE}Scanning for new dates...${NC}"

for source_dir in "${SOURCE_DIRS[@]}"; do
    find "$source_dir" -maxdepth 1 -type f ! -name '.*' ! -name 'Thumbs.db' ! -name '*.lrv' ! -name '*.thm' ! -name 'desktop.ini' -print0 | while IFS= read -r -d '' file; do
        # Get file date
        if [[ "$OSTYPE" == "darwin"* ]]; then
            stat_out=$(stat -f "%Sm" -t "%Y-%m-%d" "$file" 2>/dev/null)
            file_date="$stat_out"
        else
            stat_out=$(stat -c "%y" "$file" 2>/dev/null)
            file_date="${stat_out:0:10}"
        fi
        
        # Check if directory already exists for this date
        existing_dir=$(find "$BY_DATE_DIR" -maxdepth 1 -type d -name "${file_date}*" 2>/dev/null | head -n 1)
        
        # If no directory exists for this date, we'll need to prompt
        if [ -z "$existing_dir" ] && [ -n "$file_date" ]; then
            echo "$file_date"
        fi
    done
done | sort -u > /tmp/new_dates.txt

# Read unique dates and prompt for subtitles
if [ -s /tmp/new_dates.txt ]; then
    while IFS= read -r date; do
        if ! get_subtitle "$date" >/dev/null 2>&1; then
            prompt_for_subtitle "$date"
        fi
    done < /tmp/new_dates.txt
    rm -f /tmp/new_dates.txt
fi

output "$ORG_LOG" "----------------------------------------"

# Function to process files from a source directory
process_source_directory() {
    local source_dir="$1"
    local camera_name="$2"
    local tmpfile
    tmpfile=$(mktemp)
    copied=0
    skipped=0
    errors=0

    output "$ORG_LOG" "${BLUE}Processing $camera_name...${NC}"

    # Find all files in source directory (exclude subdirectories - only process files directly in Camera01)
    find "$source_dir" -maxdepth 1 -type f -print0 | while IFS= read -r -d '' file; do
        # Skip if not a regular file
        if [ ! -f "$file" ]; then
            continue
        fi

        # Get filename for filtering
        filename=$(basename "$file")

        # Skip system and metadata files
        case "$filename" in
            .*|Thumbs.db|*.lrv|*.thm|desktop.ini)
                continue
                ;;
        esac

        # Get file stats (size and date) in single stat call for efficiency
        if [[ "$OSTYPE" == "darwin"* ]]; then
            # macOS - get size and date in one call
            stat_out=$(stat -f "%z %Sm" -t "%Y-%m-%d" "$file")
            source_size=$(echo "$stat_out" | awk '{print $1}')
            file_date=$(echo "$stat_out" | awk '{print $2}')
        else
            # Linux - get size and date in one call
            stat_out=$(stat -c "%s %y" "$file")
            source_size=$(echo "$stat_out" | awk '{print $1}')
            file_date=$(echo "$stat_out" | awk '{print substr($2,1,10)}')
        fi

        # Find target directory - check for manually renamed directories first
        # Look for directories starting with the date (e.g., 2025-09-28 or 2025-09-28 - Event Name)
        target_subdir=""

        # Search for existing directory with date prefix (take first match)
        target_subdir=$(find "$BY_DATE_DIR" -maxdepth 1 -type d -name "${file_date}*" 2>/dev/null | head -n 1)

        # If no matching directory found, create date directory with subtitle if available
        if [ -z "$target_subdir" ]; then
            # Check if we have a subtitle for this date
            local subtitle=$(get_subtitle "$file_date")
            if [ -n "$subtitle" ]; then
                target_subdir="$BY_DATE_DIR/$file_date - $subtitle"
            else
                target_subdir="$BY_DATE_DIR/$file_date"
            fi

            if [ "$DRY_RUN" = false ]; then
                mkdir -p "$target_subdir" || {
                    output "$ORG_LOG" "${RED}[ERROR]${NC} Failed to create directory $target_subdir [$camera_name]"
                    log "$ORG_LOG" "Failed to create directory $target_subdir for $filename"
                    ((errors++))
                    continue
                }
            fi
        else
            # Log that we're using a manually named directory
            log "$ORG_LOG" "Using existing directory: $(basename "$target_subdir") for date $file_date"
        fi

        # Determine target file path
        target_file="$target_subdir/$filename"

        # Check if file already exists
        if [ -f "$target_file" ]; then
            # Get target file size
            if [[ "$OSTYPE" == "darwin"* ]]; then
                target_size=$(stat -f%z "$target_file")
            else
                target_size=$(stat -c%s "$target_file")
            fi

            # If sizes match, assume files are identical (skip expensive checksum)
            if [ "$source_size" -eq "$target_size" ]; then
                output "$ORG_LOG" "${YELLOW}[SKIP]${NC} $filename (already exists in $(basename "$target_subdir")) [$camera_name]" | tee -a "$tmpfile"
                log "$ORG_LOG" "SKIP: $filename (size match: $source_size bytes) in $(basename "$target_subdir") [$camera_name]"
                continue
            fi

            # File exists but different size - overwrite it
            output "$ORG_LOG" "${YELLOW}[OVERWRITE]${NC} $filename (different size: old=$target_size bytes, new=$source_size bytes) [$camera_name]" | tee -a "$tmpfile"
            log "$ORG_LOG" "OVERWRITE: $filename (old=$target_size bytes, new=$source_size bytes) in $(basename "$target_subdir") [$camera_name]"
            # target_file already set, will be overwritten by cp below
        fi

        # Copy file (or simulate in dry-run mode)
        if [ "$DRY_RUN" = true ]; then
            output "$ORG_LOG" "${GREEN}[DRY-RUN]${NC} Would copy $filename -> $(basename "$target_subdir")/$(basename "$target_file") [$camera_name]" | tee -a "$tmpfile"
            log "$ORG_LOG" "DRY-RUN: Would copy $filename -> $(basename "$target_subdir")/$(basename "$target_file") [$camera_name]"
            ((copied++))
        else
            if cp -p "$file" "$target_file" 2>/dev/null; then
                output "$ORG_LOG" "${GREEN}[COPY]${NC} $filename -> $(basename "$target_subdir")/$(basename "$target_file") [$camera_name]" | tee -a "$tmpfile"
                log "$ORG_LOG" "COPY: $filename -> $(basename "$target_subdir")/$(basename "$target_file") ($source_size bytes) [$camera_name]"
                ((copied++))
            else
                output "$ORG_LOG" "${RED}[ERROR]${NC} Failed to copy $filename [$camera_name]" | tee -a "$tmpfile"
                log "$ORG_LOG" "Failed to copy $filename from $file to $target_file [$camera_name]"
                ((errors++))
            fi
        fi

    done

    # Count skipped files for this source
    skipped=$(grep -c '\[SKIP\]' "$tmpfile")
    # Count copied files for this source
    copied=$(grep -c '\[COPY\]' "$tmpfile")
    # Count errors for this source
    errors=$(grep -c '\[ERROR\]' "$tmpfile")
    rm -f "$tmpfile"
}

# Process both source directories


copied=0; skipped=0; errors=0

# Only process and count sources that exist
for i in "${!SOURCE_DIRS[@]}"; do
    copied=0; skipped=0; errors=0
    process_source_directory "${SOURCE_DIRS[$i]}" "${CAMERA_NAMES[$i]}"
    sources_processed+=("${CAMERA_NAMES[$i]}")
    total_copied=$((total_copied + copied))
    total_skipped=$((total_skipped + skipped))
    total_errors=$((total_errors + errors))
done



# Summary
output "$ORG_LOG" "----------------------------------------"
output "$ORG_LOG" "${GREEN}Sync complete!${NC}"
output "$ORG_LOG" "Summary:"
output "$ORG_LOG" "  Sources processed: ${sources_processed[*]:-None}"
output "$ORG_LOG" "  Files copied: $total_copied"
output "$ORG_LOG" "  Files skipped: $total_skipped"
output "$ORG_LOG" "  Errors: $total_errors"
log "$ORG_LOG" "Summary: Sources: ${sources_processed[*]:-None}, Copied: $total_copied, Skipped: $total_skipped, Errors: $total_errors"
