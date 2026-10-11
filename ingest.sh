#!/bin/bash
# Insta360 Ingest — copies directly from mounted cameras to by_date, then syncs to Media and NAS.

BASE_DIR="/Users/USER/Movies/Insta360"
BY_DATE_DIR="$BASE_DIR/by_date"
MEDIA_DEST="/Volumes/Media/Insta360/by_date"
NAS_HOST="nas.example.com"
NAS_SHARE="Media"
# The NAS share is also named "Media", so macOS mounts it at /Volumes/Media-1
# when the local Media drive is already mounted. The suffix depends on mount
# order, so find_nas_mount looks up the real mount point. NAS_MOUNT and
# NAS_DEST are set after that lookup, in the sync section.
NAS_SUBDIR="Insta360/by_date"
LOG="$BASE_DIR/scripts/ingest.log"

# Homebrew rsync 3.x — Apple's bundled 2.6.9 lacks --out-format
RSYNC_BIN="/opt/homebrew/bin/rsync"

CAMERAS=("INSTA360X4" "Insta360GO3")

SUBTITLE_OPTIONS=(
    "Club A"
    "Club B"
    "Club C"
    "Donald Indoor"
    "Club D"
    "Other"
)

# ── rsync options ─────────────────────────────────────────────────────────────
# -rt instead of -a: skips chown/chgrp/chmod, which SMB remaps anyway.
# --out-format with a marker: one clean line per transferred file, easy to count.
# --size-only: skip a file only when the destination has the same size. This
# replaces incomplete copies from an interrupted sync. It does not compare
# times, because the NAS does not keep the times that rsync sets.
RSYNC_OPTS=(
    -rtvh
    --size-only
    --out-format=XFER%n
    --exclude=.DS_Store
    --exclude=._*
    --exclude=.Spotlight-V100
    --exclude=.Trashes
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


# NAS is only reachable on the home network. Away from home the name resolves
# to a public address where SMB never answers, so probe port 445 with a short
# timeout instead of letting the mount attempt hang.
nas_reachable() { nc -z -G 2 "$NAS_HOST" 445 >/dev/null 2>&1; }

# Prints the mount point of the NAS share (any SMB mount whose share name is
# $NAS_SHARE), or nothing when it is not mounted.
find_nas_mount() {
    mount | awk -v share="/$NAS_SHARE" '
        / \(smbfs/ && substr($1, length($1) - length(share) + 1) == share {
            sub(/^[^ ]* on /, ""); sub(/ \(smbfs.*$/, ""); print; exit
        }'
}

# find camera files — exclusions defined once, used in both passes
find_cam_files() {
    find "$1" -maxdepth 1 -type f \
        ! -name '.*' ! -name 'Thumbs.db' ! -name '*.lrv' ! -name '*.thm' ! -name 'desktop.ini' \
        -print0
}

# ── sync helpers ──────────────────────────────────────────────────────────────
# Runs one rsync, writing output to $3 and its exit code to $4.
# Exit code goes to a file because bash 3.2 can't retrieve per-job status after wait.
run_sync() {
    local src="$1" dest="$2" outfile="$3" rcfile="$4"
    mkdir -p "$dest" 2>/dev/null
    "$RSYNC_BIN" "${RSYNC_OPTS[@]}" "$src" "$dest" > "$outfile" 2>&1
    printf '%s' "$?" > "$rcfile"
    fix_mtimes "$src" "$dest" "$outfile"
}

# The NAS share ignores the times that rsync -t sets, but rsync reports no
# error. touch -r works on the same share. Copy the source modified time to
# each file that rsync transferred.
fix_mtimes() {
    local src="$1" dest="$2" outfile="$3" f
    grep '^XFER' "$outfile" | sed 's/^XFER//' | while IFS= read -r f; do
        [[ "$f" == */ ]] && continue
        [[ -f "$src/$f" && -f "$dest/$f" ]] && touch -r "$src/$f" "$dest/$f"
    done
}

# Reports results for one destination. Skipped is derived: total source files
# minus transferred, since --size-only prints nothing for skipped files.
report_sync() {
    local label="$1" outfile="$2" rcfile="$3" total="$4"
    local rc copied skipped
    rc=$(cat "$rcfile" 2>/dev/null || echo 1)
    cat "$outfile" >> "$LOG"

    if [[ "$rc" -eq 0 ]]; then
        copied=$(grep '^XFER' "$outfile" | grep -vc '/$' | tr -d ' ')
        copied=$(( copied ))
        skipped=$(( total - copied ))
        (( skipped < 0 )) && skipped=0
        say "${GREEN}${label} sync complete:${NC} $copied copied, $skipped skipped"
        log "${label} sync done: copied=$copied skipped=$skipped"
    else
        say "${RED}${label} sync FAILED (rsync exit $rc)${NC}"
        log "${label} sync FAILED exit=$rc"
    fi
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

if [[ ! -x "$RSYNC_BIN" ]]; then
    say "${RED}rsync not found at $RSYNC_BIN — install with: brew install rsync${NC}"
    log "ERROR rsync missing at $RSYNC_BIN"
    exit 1
fi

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

# ── sync by_date → Media and NAS, concurrently ───────────────────────────────
# Both destinations are independent, so running them in parallel roughly halves
# wall time and lets the NAS transfer use bandwidth the Media copy isn't.

source_total=$(find "$BY_DATE_DIR" -type f ! -name '.*' 2>/dev/null | wc -l | tr -d ' ')

media_pid=""; nas_pid=""
media_out=""; media_rc=""; nas_out=""; nas_rc=""

NAS_MOUNT=$(find_nas_mount)

# If the local drive is absent, the NAS share can take the /Volumes/Media name.
# Do not treat the NAS as the local Media drive.
if [[ -d "/Volumes/Media" && "$NAS_MOUNT" != "/Volumes/Media" ]]; then
    say "${BLUE}[$(date '+%H:%M:%S')] Media sync started...${NC}"
    log "Starting Media sync"
    media_out=$(mktemp); media_rc=$(mktemp)
    run_sync "$BY_DATE_DIR/" "$MEDIA_DEST/" "$media_out" "$media_rc" &
    media_pid=$!
else
    say "${YELLOW}Media volume not mounted — skipping sync.${NC}"
    log "Media volume not mounted, skipped"
fi

nas_skipped=""
if [[ -z "$NAS_MOUNT" ]] && ! nas_reachable; then
    nas_skipped=1
    say "${YELLOW}NAS unreachable ($NAS_HOST) — not at home? Skipping NAS sync.${NC}"
    log "NAS unreachable, skipped"
elif [[ -z "$NAS_MOUNT" ]]; then
    say "${BLUE}NAS not mounted — attempting to mount smb://$NAS_HOST/$NAS_SHARE...${NC}"
    log "NAS not mounted, attempting mount"
    osascript -e "mount volume \"smb://$NAS_HOST/$NAS_SHARE\"" >/dev/null 2>&1
    for _i in {1..15}; do
        sleep 1
        NAS_MOUNT=$(find_nas_mount)
        [[ -n "$NAS_MOUNT" ]] && break
    done
fi

if [[ -n "$NAS_MOUNT" && -d "$NAS_MOUNT" ]]; then
    NAS_DEST="$NAS_MOUNT/$NAS_SUBDIR"
    say "${BLUE}NAS destination: $NAS_DEST${NC}"
    say "${BLUE}[$(date '+%H:%M:%S')] NAS sync started...${NC}"
    log "Starting NAS sync"
    nas_out=$(mktemp); nas_rc=$(mktemp)
    run_sync "$BY_DATE_DIR/" "$NAS_DEST/" "$nas_out" "$nas_rc" &
    nas_pid=$!
elif [[ -z "$nas_skipped" ]]; then
    say "${YELLOW}NAS not mounted — skipping sync.${NC}"
    log "NAS not mounted, skipped"
fi

if [[ -n "$media_pid" || -n "$nas_pid" ]]; then
    say "${BLUE}Transferring (tail -f \"$LOG\" in another window for detail)...${NC}"

    if [[ -n "$media_pid" ]]; then
        wait "$media_pid"
        say "${GREEN}[$(date '+%H:%M:%S')] Media sync finished.${NC}"
        log "Media sync finished"
    fi
    if [[ -n "$nas_pid" ]]; then
        wait "$nas_pid"
        say "${GREEN}[$(date '+%H:%M:%S')] NAS sync finished.${NC}"
        log "NAS sync finished"
    fi

    say "----------------------------------------"
    [[ -n "$media_out" ]] && report_sync "Media" "$media_out" "$media_rc" "$source_total"
    [[ -n "$nas_out"   ]] && report_sync "NAS"   "$nas_out"   "$nas_rc"   "$source_total"

    rm -f "$media_out" "$media_rc" "$nas_out" "$nas_rc"
fi

say "${BLUE}========================================${NC}"
read -rp "Press ENTER to close..."