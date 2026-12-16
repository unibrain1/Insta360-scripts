# Copy this file to ingest.local.sh and change the values. Git ignores ingest.local.sh.
# A setting that you leave out keeps its default (see the top of ingest.sh).

# The NAS. Without NAS_HOST the NAS sync is skipped.
NAS_HOST="nas.example.com"
NAS_SHARE="MediaArchive"

# The drive for the second copy. Without MEDIA_VOLUME the Media sync is skipped.
# The copy goes to $MEDIA_VOLUME/Insta360/by_date.
MEDIA_VOLUME="/Volumes/Media"

# The volume names of your cameras when they are connected.
CAMERAS=("INSTA360X4" "Insta360GO3" "Insta360GO2")

# The labels that ingest.sh offers for a new date. Keep "Other" last.
SUBTITLE_OPTIONS=("Match" "Practice" "Other")

# Path of rsync 3.x. Empty: ingest.sh looks in Homebrew and in PATH.
# RSYNC_BIN="/opt/homebrew/bin/rsync"
