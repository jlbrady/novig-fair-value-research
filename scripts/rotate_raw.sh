#!/usr/bin/env bash
# Rotate and gzip raw JSONL archives so the server disk does not fill.
#
#   scripts/rotate_raw.sh [raw-dir]          # default /opt/sillysportsdash/data/raw
#   MIN_BYTES=100000000 scripts/rotate_raw.sh
#
# The Kalshi REST archive grows ~380 MB/hour and Owls ~110 MB/hour; both compress ~20:1.
# `Store.append` reopens the file for every record, so renaming the live file is safe: the
# next append creates a fresh one. Each rotated segment is kept, as
# `<stream>-<UTC timestamp>.jsonl.gz` (read with `gzip -dc` or Python's `gzip.open`).
# Nothing is deleted. Installed as an hourly cron job by deploy/cron-sillysportsdash.
set -euo pipefail

DIR="${1:-/opt/sillysportsdash/data/raw}"
MIN_BYTES="${MIN_BYTES:-100000000}"

exec 9>/tmp/sillysportsdash-rotate.lock
flock -n 9 || { echo "rotation already running"; exit 0; }

for file in "$DIR"/*.jsonl; do
  [ -f "$file" ] || continue
  size=$(stat -c %s "$file")
  [ "$size" -ge "$MIN_BYTES" ] || continue
  segment="${file%.jsonl}-$(date -u +%Y%m%dT%H%M%SZ).jsonl"
  mv "$file" "$segment"
  # An append that opened the file just before the rename finishes within milliseconds.
  sleep 5
  # Compress to a temporary name and rename, so a reader never sees a partial .jsonl.gz
  # next to the full .jsonl (bug hunt M5); readers skip a .jsonl whose .gz exists.
  nice -n 19 gzip -6 -c "$segment" > "$segment.gz.tmp"
  mv "$segment.gz.tmp" "$segment.gz"
  rm "$segment"
  echo "$(date -u +%FT%TZ) rotated $(basename "$file"): $size bytes -> $(stat -c %s "$segment.gz")"
done
