#!/usr/bin/env bash
# Rotate and gzip append-only JSONL logs so the server disk does not fill.
#
#   scripts/rotate_raw.sh [data-dir]  (writes <data-dir>/ops/rotation.json on exit)
#           # default /opt/sillysportsdash/data
#   MIN_BYTES=100000000 scripts/rotate_raw.sh
#
# Rotated: every live `raw/<stream>.jsonl`, plus `normalized/quotes.jsonl`,
# `normalized/rejections.jsonl` and `derived/board_census_rows.jsonl` (together ~2 GB/day
# uncompressed; all compress ~20:1). A file over MIN_BYTES is renamed to
# `<stream>-<UTC timestamp>.jsonl`, gzipped to `<stream>-<UTC timestamp>.jsonl.gz`, and the
# plain segment removed. Writers reopen the file for every append, so renaming the live file
# is safe: the next append creates a fresh one. Read every segment with
# `nfr.storage.iter_jsonl_lines(path)`. Nothing is deleted except a segment's own temporary
# or plain copy once its .gz is complete.
#
# Failure handling (2026-11-19 incident: the disk filled, gzip failed, and each later run
# renamed the already-rotated segment again, chaining timestamps onto its name):
# * only live files (no timestamp in the name) are rotated;
# * a segment left uncompressed by an earlier run is finished first, under its first
#   timestamp; an orphaned partial `.gz.tmp` is removed;
# * compression is skipped, not started, while free space is below the segment's size / 4
#   plus FREE_RESERVE_BYTES.
#
# Installed as an hourly cron job by deploy/cron-sillysportsdash.
set -euo pipefail

DATA="${1:-/opt/sillysportsdash/data}"
MIN_BYTES="${MIN_BYTES:-100000000}"
FREE_RESERVE_BYTES="${FREE_RESERVE_BYTES:-1000000000}"
EXTRA=(normalized/quotes.jsonl normalized/rejections.jsonl derived/board_census_rows.jsonl derived/venue_census_rows.jsonl)
STAMP='-[0-9]{8}T[0-9]{6}Z'

exec 9>/tmp/sillysportsdash-rotate.lock
flock -n 9 || { echo "rotation already running"; exit 0; }

log() { echo "$(date -u +%FT%TZ) $*"; LAST="$*"; }
LAST=""
STARTED=$(date -u +%FT%TZ)
# Status for the System page (scripts/host_agent.py reads it): written on every exit.
record_status() {
  local code=$? out="$DATA/ops/rotation.json"
  mkdir -p "$DATA/ops" 2>/dev/null || return 0
  printf '{"started_at":"%s","finished_at":"%s","exit_code":%d,"last_message":"%s"}\n' \
    "$STARTED" "$(date -u +%FT%TZ)" "$code" "${LAST//\"/\'}" > "$out.tmp" 2>/dev/null &&
    mv "$out.tmp" "$out" 2>/dev/null || true
}
trap record_status EXIT
free_bytes() { df --output=avail -B1 "$1" | tail -1 | tr -d ' '; }

# Compress one plain segment to <segment>.gz; leaves the plain segment if anything fails.
compress() {
  local segment="$1" size need
  size=$(stat -c %s "$segment")
  need=$((size / 4 + FREE_RESERVE_BYTES))
  if [ "$(free_bytes "$segment")" -lt "$need" ]; then
    log "skipped $(basename "$segment"): needs $need bytes free"
    return 1
  fi
  if ! nice -n 19 gzip -6 -c "$segment" > "$segment.gz.tmp"; then
    rm -f "$segment.gz.tmp"
    log "gzip failed for $(basename "$segment"); kept the plain segment"
    return 1
  fi
  # Compress to a temporary name and rename, so a reader never sees a partial .jsonl.gz
  # next to the full .jsonl (bug hunt M5); readers skip a .jsonl whose .gz exists.
  mv "$segment.gz.tmp" "$segment.gz"
  rm "$segment"
  log "compressed $(basename "$segment"): $size bytes -> $(stat -c %s "$segment.gz")"
}

status=0
targets=()
for file in "$DATA"/raw/*.jsonl; do
  [ -f "$file" ] || continue
  basename "$file" | grep -qE -- "$STAMP" && continue
  targets+=("$file")
done
for rel in "${EXTRA[@]}"; do
  [ -f "$DATA/$rel" ] && targets+=("$DATA/$rel")
done

dirs=$( (echo "$DATA/raw"; for rel in "${EXTRA[@]}"; do dirname "$DATA/$rel"; done) | sort -u)
for dir in $dirs; do
  [ -d "$dir" ] || continue
  # Orphaned partial output of a failed compression.
  for tmp in "$dir"/*.jsonl.gz.tmp; do
    [ -f "$tmp" ] || continue
    rm -f "$tmp"
    log "removed partial $(basename "$tmp")"
  done
  # Segments a failed run left uncompressed (possibly with chained timestamps).
  for segment in "$dir"/*.jsonl; do
    [ -f "$segment" ] || continue
    name=$(basename "$segment")
    echo "$name" | grep -qE -- "$STAMP" || continue
    # Stream names contain no '-', so the first stamp is the one right after the stream.
    first=$(echo "$name" | sed -E "s/^([^-]+${STAMP})(-.*)?\.jsonl$/\1.jsonl/")
    if [ "$first" != "$name" ] && [ ! -e "$dir/$first" ] && [ ! -e "$dir/$first.gz" ]; then
      mv "$segment" "$dir/$first"
      log "renamed $name -> $first"
      segment="$dir/$first"
    fi
    if [ -e "$segment.gz" ]; then
      rm "$segment"
    else
      compress "$segment" || status=1
    fi
  done
done

for file in "${targets[@]}"; do
  size=$(stat -c %s "$file")
  [ "$size" -ge "$MIN_BYTES" ] || continue
  segment="${file%.jsonl}-$(date -u +%Y%m%dT%H%M%SZ).jsonl"
  mv "$file" "$segment"
  # An append that opened the file just before the rename finishes within milliseconds.
  sleep 5
  compress "$segment" || status=1
done
exit $status
