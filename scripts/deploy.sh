#!/usr/bin/env bash
# Deploy a committed ref (default origin/main) to the production server.
#
#   scripts/deploy.sh                 # api + runner + executor from origin/main
#   SERVICES=api scripts/deploy.sh    # API only; the runner keeps cycling
#   scripts/deploy.sh <git-ref>       # a specific commit (e.g. for rollback)
#   VERIFY_ONLY=1 scripts/deploy.sh   # only run the post-deploy health checks
#
# Steps: back up the database, runner state and current source on the server, keeping the
# newest KEEP_BACKUPS (default 3) of each deploy-backup kind (owner-approved 2026-11-14; other
# files in backups/ are never touched). The database backup is gzipped (a 7.5 GB store was
# 5.7 GB per plain copy on 2026-11-18), and the deploy aborts before it if the plain copy would
# leave less than MIN_FREE_BYTES free. rsync a clean
# `git archive` of the ref (never data/, secrets/, .env or backups/); rebuild while the runner
# is idle between cycles; verify the API and that the runner completes two more cycles.
set -euo pipefail

REF="${1:-origin/main}"
HOST="${DEPLOY_HOST:-root@162.243.122.231}"
KEY="${DEPLOY_KEY:-$HOME/.ssh/sillysportsdash_server}"
ROOT="${DEPLOY_ROOT:-/opt/sillysportsdash}"
SERVICES="${SERVICES:-api runner executor}"
KEEP_BACKUPS="${KEEP_BACKUPS:-3}"
# Free space that must remain after the plain database copy is written (deploys abort first).
MIN_FREE_BYTES="${MIN_FREE_BYTES:-2000000000}"
SSH=(ssh -i "$KEY" -o ConnectTimeout=15 "$HOST")

# Remote health check: API responds, the runner advances two cycles without failures, and
# exactly one runner container exists.
VERIFY="cd $ROOT
  heartbeat() { python3 -c \"import json;h=json.load(open('data/runner/live/heartbeat.json'));print(h['\$1'])\"; }
  for i in \$(seq 1 30); do curl -fsS http://127.0.0.1:8000/api/v1/health >/dev/null 2>&1 && break; sleep 2; done
  curl -fsS http://127.0.0.1:8000/api/v1/health >/dev/null && echo 'api: healthy' || { echo 'api: DOWN'; exit 1; }
  echo \"deployed commit: \$(cat DEPLOYED_COMMIT 2>/dev/null || echo unknown)\"
  before=\$(heartbeat cycles_completed)
  for i in \$(seq 1 90); do [ \$(heartbeat cycles_completed) -ge \$((before + 2)) ] && break; sleep 4; done
  after=\$(heartbeat cycles_completed); failures=\$(heartbeat consecutive_failures)
  echo \"runner: cycles \$before -> \$after, consecutive_failures \$failures\"
  runners=\$(docker compose -f docker-compose.backend.yml ps -q runner | wc -l)
  echo \"runner containers: \$runners\"
  [ \$after -ge \$((before + 2)) ] && [ \$failures = 0 ] && [ \$runners = 1 ]"

if [ -n "${VERIFY_ONLY:-}" ]; then
  "${SSH[@]}" "$VERIFY"
  exit
fi

cd "$(git rev-parse --show-toplevel)"
git fetch -q origin
COMMIT="$(git rev-parse --short "$REF")"
RELEASE="$(mktemp -d)"
trap 'rm -rf "$RELEASE"' EXIT
git archive "$REF" | tar -x -C "$RELEASE"
echo "$COMMIT" > "$RELEASE/DEPLOYED_COMMIT"
echo "deploying $COMMIT ($REF) -> $HOST:$ROOT [$SERVICES]"

"${SSH[@]}" "set -e; cd $ROOT; T=\$(date -u +%Y%m%dT%H%M%SZ); mkdir -p backups
  # The plain .backup copy needs the database's size free until it is gzipped (~4:1).
  need=\$(( \$(stat -c %s data/research.db) + $MIN_FREE_BYTES ))
  free=\$(df --output=avail -B1 / | tail -1 | tr -d ' ')
  [ \$free -ge \$need ] || { echo \"deploy aborted: \$free bytes free, backup needs \$need\"; exit 1; }
  sqlite3 data/research.db \".backup backups/research-pre-$COMMIT-\$T.db\"
  nice -n 19 gzip -4 backups/research-pre-$COMMIT-\$T.db
  tar czf backups/runner-state-pre-$COMMIT-\$T.tar.gz data/runner/live \$(ls data/derived/paper_*_cursor.json 2>/dev/null)
  tar czf backups/source-pre-$COMMIT-\$T.tar.gz --exclude=./data --exclude=./backups --exclude=./secrets --exclude=./.env .
  echo backup \$T: previous \$(cat DEPLOYED_COMMIT 2>/dev/null || echo unknown)
  for kind in 'research-pre-*.db*' 'runner-state-pre-*.tar.gz' 'source-pre-*.tar.gz'; do
    ls -1t backups/\$kind 2>/dev/null | tail -n +$((KEEP_BACKUPS + 1)) | xargs -r rm -f --
  done
  echo disk: \$(df -h --output=avail,pcent / | tail -1)"

rsync -a -e "ssh -i $KEY" --exclude data --exclude secrets --exclude .env --exclude backups \
  "$RELEASE/" "$HOST:$ROOT/"

"${SSH[@]}" "set -e; cd $ROOT
  status() { python3 -c \"import json;print(json.load(open('data/runner/live/heartbeat.json'))['status'])\"; }
  # Rebuild between cycles so no worker is interrupted mid-scan.
  for i in \$(seq 1 75); do [ \"\$(status)\" = waiting_interval ] && break; sleep 4; done
  docker compose -f docker-compose.backend.yml up -d --build $SERVICES 2>&1
  install -m 0644 deploy/cron-sillysportsdash /etc/cron.d/sillysportsdash
  # Bound the Docker build cache each deploy adds to (owner-approved cleanup, 2026-12-01).
  docker builder prune -f --keep-storage 2GB >/dev/null 2>&1 || true"
"${SSH[@]}" "$VERIFY"
echo "deployed $COMMIT"
