#!/bin/bash
# Insta360 Ingest — copies directly from mounted cameras to by_date, then syncs to Media and NAS.

BASE_DIR="/Users/USER/Movies/Insta360"
BY_DATE_DIR="$BASE_DIR/by_date"
MEDIA_DEST="/Volumes/Media/Insta360/by_date"
NAS_MOUNT="/Volumes/home/USER"
NAS_DEST="$NAS_MOUNT/Movies/Insta360/by_date"
LOG="$BASE_DIR/scripts/ingest.log"

CAMERAS=("INSTA360X4" "Insta360GO3")

SUBTITLE_OPTIONS=(
    "Club A"
    "Club B"
    "Club C"
    "Donald Indoor"
    "Club D"
    "Other"
)

# ── colors ────────────────────────────────────────────────────────────────────
if [[ -t 1 ]]; then
    RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
    BLUE='\033[0;34m'; NC='\033[0m'
else
    RED=''; GREEN=''; YELLOW=''; BLUE=''; NC=''
fi

# ── helpers ───────────────────────────────────────────────────────────────────
log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }

# Print colored to terminal; strip color literals before writing to log.
say() {
    printf '%b\n' "$*"
    local plain="$*"
    if [[ -t 1 ]]; then
        plain="${plain//$RED/}"; plain="${plain//$GREEN/}"
        plain="${plain//$YELLOW/}"; plain="${plain//$BLUE/}"; plain="${plain//$NC/}"
    fi
    printf '%s\n' "$plain" >> "$LOG"
}


# find camera files — exclusions defined once, used in both passes
find_cam_files() {
    find "$1" -maxdepth 1 -type f \
        ! -name '.*' ! -name 'Thumbs.db' ! -name '*.lrv' ! -name '*.thm' ! -name 'desktop.ini' \
        -print0
}

# ── subtitle map (parallel arrays — bash 3.2 compatible) ─────────────────────
declare -a _SUB_DATES=()
declare -a _SUB_VALS=()

get_subtitle() {
    local d="$1" i
    for i in "${!_SUB_DATES[@]}"; do
        [[ "${_SUB_DATES[$i]}" == "$d" ]] && { printf '%s' "${_SUB_VALS[$i]}"; return 0; }
    done
    return 1
}
store_subtitle() { _SUB_DATES+=("$1"); _SUB_VALS+=("$2"); }

# ── dir cache: date prefix → full path (avoids find per file in hot loop) ────
declare -a _DC_DATES=()
declare -a _DC_PATHS=()

_dc_init() {
    while IFS= read -r -d '' d; do
        local dname="${d##*/}"
        _DC_DATES+=("${dname:0:10}")
        _DC_PATHS+=("$d")
    done < <(find "$BY_DATE_DIR" -mindepth 1 -maxdepth 1 -type d -print0 2>/dev/null)
}

_dc_lookup() {
    local date="$1" i
    for i in "${!_DC_DATES[@]}"; do
        [[ "${_DC_DATES[$i]}" == "$date" ]] && { printf '%s' "${_DC_PATHS[$i]}"; return 0; }
    done
    return 1
}
_dc_add() { _DC_DATES+=("$1"); _DC_PATHS+=("$2"); }

# ── subtitle prompt ───────────────────────────────────────────────────────────
prompt_subtitle() {
    local date="$1"
    say ""
    say "${BLUE}New date: $date${NC}"
    say "Select event label:"
    local i
    for i in "${!SUBTITLE_OPTIONS[@]}"; do
        say "  $((i+1)). ${SUBTITLE_OPTIONS[$i]}"
    done
    say ""
    local choice
    while true; do
        read -rp "Choice (1-${#SUBTITLE_OPTIONS[@]}): " choice < /dev/tty
        [[ "$choice" =~ ^[0-9]+$ ]] && (( choice >= 1 && choice <= ${#SUBTITLE_OPTIONS[@]} )) && break
        say "${RED}Enter a number between 1 and ${#SUBTITLE_OPTIONS[@]}.${NC}"
    done
    local selected="${SUBTITLE_OPTIONS[$((choice-1))]}"
    if [[ "$selected" == "Other" ]]; then
        local custom
        while true; do
            read -rp "Custom label: " custom < /dev/tty
            [[ -n "$custom" ]] && break
            say "${RED}Label cannot be empty.${NC}"
        done
        selected="$custom"
    fi
    store_subtitle "$date" "$selected"
    say "${GREEN}Label set: $date → $selected${NC}"
}

# ── main ──────────────────────────────────────────────────────────────────────
trap 'log "Script interrupted"; exit 130' INT TERM

say "${BLUE}========================================"
say "Insta360 Ingest"
say "========================================${NC}"
log "Starting ingest"

mkdir -p "$BY_DATE_DIR"

total_copied=0; total_skipped=0; total_errors=0

# Find mounted cameras
mounted=()
for cam in "${CAMERAS[@]}"; do
    [[ -d "/Volumes/$cam/DCIM/Camera01" ]] && mounted+=("$cam")
done

if [[ ${#mounted[@]} -eq 0 ]]; then
    say "${YELLOW}No cameras mounted — skipping camera ingest.${NC}"
else
    _dc_init  # build dir cache once from existing by_date dirs

    # ── pass 1: collect new dates across all cameras, prompt once each ────────
    say "${BLUE}Scanning for new dates...${NC}"

    while IFS= read -r d; do
        get_subtitle "$d" >/dev/null 2>&1 || prompt_subtitle "$d"
    done < <(
        for cam in "${mounted[@]}"; do
            while IFS= read -r -d '' file; do
                fdate=$(stat -f "%Sm" -t "%Y-%m-%d" "$file" 2>/dev/null) || continue
                _dc_lookup "$fdate" >/dev/null || printf '%s\n' "$fdate"
            done < <(find_cam_files "/Volumes/$cam/DCIM/Camera01")
        done | sort -u
    )

    say "----------------------------------------"

    # ── pass 2: copy files directly to by_date ────────────────────────────────
    for cam in "${mounted[@]}"; do
        src="/Volumes/$cam/DCIM/Camera01"
        say "${BLUE}Copying from $cam...${NC}"

        copied=0; skipped=0; errors=0

        while IFS= read -r -d '' file; do
            fname="${file##*/}"

            stat_out=$(stat -f "%z %Sm" -t "%Y-%m-%d" "$file" 2>/dev/null) || continue
            src_size="${stat_out%% *}"
            fdate="${stat_out##* }"

            # Resolve target directory from cache
            target_dir=$(_dc_lookup "$fdate" || true)
            if [[ -z "$target_dir" ]]; then
                subtitle=$(get_subtitle "$fdate" || true)
                target_dir="$BY_DATE_DIR/$fdate${subtitle:+ - $subtitle}"
                mkdir -p "$target_dir" || {
                    say "${RED}[ERROR]${NC} mkdir failed: $target_dir"
                    log "ERROR mkdir $target_dir"
                    ((errors++)); continue
                }
                _dc_add "$fdate" "$target_dir"
            fi

            target="$target_dir/$fname"
            tdir="${target_dir##*/}"

            # Skip or overwrite based on size
            if [[ -f "$target" ]]; then
                tgt_size=$(stat -f%z "$target")
                if [[ "$src_size" -eq "$tgt_size" ]]; then
                    say "${YELLOW}[SKIP]${NC}  $fname → $tdir"
                    log "SKIP $fname (size match $src_size)"
                    ((skipped++)); continue
                fi
                say "${YELLOW}[OVERWRITE]${NC} $fname (${tgt_size}→${src_size} bytes)"
                log "OVERWRITE $fname old=$tgt_size new=$src_size"
            fi

            if cp -p "$file" "$target" 2>/dev/null; then
                say "${GREEN}[COPY]${NC}  $fname → $tdir"
                log "COPY $fname → $tdir ($src_size bytes) [$cam]"
                ((copied++))
            else
                say "${RED}[ERROR]${NC} Failed to copy $fname [$cam]"
                log "ERROR copying $file → $target [$cam]"
                ((errors++))
            fi
        done < <(find_cam_files "$src")

        say "  ${cam}: $copied copied, $skipped skipped, $errors errors"

        ((total_copied  += copied))
        ((total_skipped += skipped))
        ((total_errors  += errors))
    done

    say "----------------------------------------"
    say "${GREEN}Ingest complete:${NC} $total_copied copied, $total_skipped skipped, $total_errors errors"
    log "Ingest done: copied=$total_copied skipped=$total_skipped errors=$total_errors"
fi

say ""

# ── sync by_date → Media volume ───────────────────────────────────────────────
if [[ -d "/Volumes/Media" ]]; then
    say "${BLUE}Syncing to Media volume...${NC}"
    log "Starting Media sync"
    mkdir -p "$MEDIA_DEST"
    _rsync_tmp=$(mktemp)
    rsync -avh --progress --ignore-existing --modify-window=1 \
        --exclude='.DS_Store' --exclude='.Spotlight-V100' --exclude='.Trashes' \
        "$BY_DATE_DIR/" "$MEDIA_DEST/" > "$_rsync_tmp" 2>&1
    sync_status=$?
    cat "$_rsync_tmp" >> "$LOG"
    if [[ $sync_status -eq 0 ]]; then
        read m_copied m_skipped < <(awk '
            /Skip existing/ { s++ }
            /to-check=/ && !/Skip existing/ { t++ }
            END { print t+0, s+0 }
        ' "$_rsync_tmp")
        say "${GREEN}Media sync complete:${NC} $m_copied copied, $m_skipped skipped"
        log "Media sync done: copied=$m_copied skipped=$m_skipped"
    else
        say "${RED}Media sync FAILED (rsync exit $sync_status)${NC}"
        log "Media sync FAILED exit=$sync_status"
    fi
    rm -f "$_rsync_tmp"
else
    say "${YELLOW}Media volume not mounted — skipping sync.${NC}"
    log "Media volume not mounted, skipped"
fi

# ── sync by_date → NAS ───────────────────────────────────────────────────────
if [[ -d "$NAS_MOUNT" ]]; then
    say "${BLUE}Syncing to NAS...${NC}"
    log "Starting NAS sync"
    mkdir -p "$NAS_DEST"
    _rsync_tmp=$(mktemp)
    rsync -avh --progress --ignore-existing --modify-window=1 \
        --exclude='.DS_Store' --exclude='.Spotlight-V100' --exclude='.Trashes' \
        "$BY_DATE_DIR/" "$NAS_DEST/" > "$_rsync_tmp" 2>&1
    sync_status=$?
    cat "$_rsync_tmp" >> "$LOG"
    if [[ $sync_status -eq 0 ]]; then
        read n_copied n_skipped < <(awk '
            /Skip existing/ { s++ }
            /to-check=/ && !/Skip existing/ { t++ }
            END { print t+0, s+0 }
        ' "$_rsync_tmp")
        say "${GREEN}NAS sync complete:${NC} $n_copied copied, $n_skipped skipped"
        log "NAS sync done: copied=$n_copied skipped=$n_skipped"
    else
        say "${RED}NAS sync FAILED (rsync exit $sync_status)${NC}"
        log "NAS sync FAILED exit=$sync_status"
    fi
    rm -f "$_rsync_tmp"
else
    say "${YELLOW}NAS not mounted — skipping sync.${NC}"
    log "NAS not mounted, skipped"
fi

say "${BLUE}========================================${NC}"
read -rp "Press ENTER to close..."
