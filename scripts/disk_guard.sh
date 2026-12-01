#!/usr/bin/env bash
# Pause the runner before the disk fills; resume it once space is back.
#
#   scripts/disk_guard.sh                    # from cron every 5 minutes
#   MIN_FREE_BYTES=3000000000 RESUME_FREE_BYTES=6000000000 scripts/disk_guard.sh
#
# 2026-11-19 -> 11-28: the disk filled, the runner stopped recording, and rsyslogd and journald
# spent nine days at 100% CPU reporting each other's "No space left on device" errors. The
# runner is the only steady writer (database, raw archives, census rows), so stopping it
# keeps the disk from filling; the API keeps serving what is stored. Only a runner this
# script stopped is restarted (marker file), never one stopped by hand or by a deploy.
set -euo pipefail

ROOT="${DEPLOY_ROOT:-/opt/sillysportsdash}"
MIN_FREE_BYTES="${MIN_FREE_BYTES:-3000000000}"
RESUME_FREE_BYTES="${RESUME_FREE_BYTES:-6000000000}"
MARKER="$ROOT/data/runner/paused-by-disk-guard"

cd "$ROOT"
free=$(df --output=avail -B1 "$ROOT" | tail -1 | tr -d ' ')
running=$(docker compose -f docker-compose.backend.yml ps -q --status running runner | wc -l)
stamp=$(date -u +%FT%TZ)

action=none
if [ "$free" -lt "$MIN_FREE_BYTES" ] && [ "$running" -gt 0 ]; then
  action=paused
  docker compose -f docker-compose.backend.yml stop runner >/dev/null 2>&1
  echo "$stamp free=$free" > "$MARKER" || true
  echo "$stamp paused runner: $free bytes free (< $MIN_FREE_BYTES)"
elif [ -f "$MARKER" ] && [ "$free" -ge "$RESUME_FREE_BYTES" ] && [ "$running" -eq 0 ]; then
  action=resumed
  docker compose -f docker-compose.backend.yml start runner >/dev/null 2>&1
  rm -f "$MARKER"
  echo "$stamp resumed runner: $free bytes free"
fi

# Status for the System page (scripts/host_agent.py reads it).
paused=false
[ -f "$MARKER" ] && paused=true
running_after=false
case "$action" in
  resumed) running_after=true ;;
  paused) running_after=false ;;
  *) [ "$running" -gt 0 ] && running_after=true ;;
esac
mkdir -p data/ops
printf '{"checked_at":"%s","free_bytes":%s,"min_free_bytes":%s,"resume_free_bytes":%s,"runner_running":%s,"paused_by_guard":%s,"action":"%s"}\n' \
  "$stamp" "$free" "$MIN_FREE_BYTES" "$RESUME_FREE_BYTES" \
  "$running_after" \
  "$paused" "$action" > data/ops/disk_guard.json.tmp && mv data/ops/disk_guard.json.tmp data/ops/disk_guard.json
