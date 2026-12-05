#!/usr/bin/env bash
# Deploy a committed ref (default origin/main) to the production server.
#
#   scripts/deploy.sh                 # api + runner + executor from origin/main
#   SERVICES=api scripts/deploy.sh    # rebuild the API only (runner + executor still pause
#                                     # for the backup, then restart on their images)
#   scripts/deploy.sh <git-ref>       # a specific commit (e.g. for rollback)
#   VERIFY_ONLY=1 scripts/deploy.sh   # only run the post-deploy health checks
#   CODE_ONLY=1 SERVICES=runner scripts/deploy.sh
#                                     # code-only: real money stays as it is (see below)
#
# CODE_ONLY=1 (owner request 2026-12-05) updates api and/or runner without disarming or
# stopping anything and without a database backup: it backs up the current source, rsyncs,
# builds the new images while the old containers keep running, restarts the API at once and the
# runner only between cycles, then runs the same checks. It refuses the executor (an executor
# change always goes through the full deploy, so real money is turned off and the owner
# re-arms) and any release whose database definition differs from the deployed commit
# (src/nfr/persistence/models.py or db.py: the schema is migrated on start, so that needs the
# full deploy's backup). On failure nothing is started or stopped; the deploy is recorded failed.
#
# Steps: record the deploy in data/ops/deploy.json (the System page reads it, so the stopped
# containers, the gzip and the backup's disk use show as "paused for deploy", not faults); turn
# real money off and stop the executor and runner (their writes restart SQLite's online
# backup, which then never finishes); back up the database, runner state and current source
# on the server, keeping the newest KEEP_BACKUPS (default 3) of each deploy-backup kind (owner-approved 2026-11-14; other
# files in backups/ are never touched). The database backup is gzipped (a 7.5 GB store was
# 5.7 GB per plain copy on 2026-11-18), and the deploy aborts before it if the plain copy would
# leave less than MIN_FREE_BYTES free. rsync a clean
# `git archive` of the ref (never data/, secrets/, .env or backups/); rebuild while the runner
# is stopped; start every service again; verify the API and that the runner completes two more
# cycles; record the outcome. If any step fails, the runner and executor are started again on
# the images they had (real money stays off) and the deploy is recorded as failed.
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
STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
MARKED=""
COMPOSE="docker compose -f docker-compose.backend.yml"

# Write data/ops/deploy.json; a finished or failed deploy is also appended to deploys.jsonl
# (newest 100 kept). JSON is built here and sent on stdin, so no quoting crosses SSH.
MODE="$([ -n "${CODE_ONLY:-}" ] && echo code-only || echo full)"
mark() {
  python3 -c 'import json,sys
state, commit, services, started, finished, mode = sys.argv[1:7]
print(json.dumps({"state": state, "commit": commit, "services": services, "mode": mode,
                  "started_at": started, "finished_at": finished or None}))' \
    "$1" "$COMMIT" "$SERVICES" "$STARTED" "${2:-}" "$MODE" |
    "${SSH[@]}" "cd $ROOT; mkdir -p data/ops
      cat > data/ops/deploy.json.tmp && mv data/ops/deploy.json.tmp data/ops/deploy.json
      if [ $1 != running ]; then
        cat data/ops/deploy.json >> data/ops/deploys.jsonl
        tail -n 100 data/ops/deploys.jsonl > data/ops/deploys.jsonl.tmp
        mv data/ops/deploys.jsonl.tmp data/ops/deploys.jsonl
      fi"
}

on_exit() {
  local code=$?
  rm -rf "$RELEASE"
  [ -n "$MARKED" ] || return 0
  if [ $code -ne 0 ] && [ "$MODE" = code-only ]; then
    echo "code-only deploy FAILED (exit $code): nothing was stopped; check the containers" >&2
    mark failed "$(date -u +%Y-%m-%dT%H:%M:%SZ)" || true
  elif [ $code -ne 0 ]; then
    echo "deploy FAILED (exit $code): starting the runner and executor again on their images" >&2
    "${SSH[@]}" "cd $ROOT; $COMPOSE start executor runner" >&2 || true
    mark failed "$(date -u +%Y-%m-%dT%H:%M:%SZ)" || true
  else
    mark finished "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  fi
}
trap on_exit EXIT

if [ "$MODE" = code-only ]; then
  for service in $SERVICES; do
    case "$service" in
      api | runner) ;;
      *) echo "CODE_ONLY refuses '$service': only api and runner (executor changes need the full deploy)" >&2
         exit 1 ;;
    esac
  done
  DEPLOYED="$("${SSH[@]}" "cat $ROOT/DEPLOYED_COMMIT 2>/dev/null" || true)"
  if [ -z "$DEPLOYED" ] || ! git cat-file -e "$DEPLOYED^{commit}" 2>/dev/null; then
    echo "CODE_ONLY refused: the deployed commit '${DEPLOYED:-unknown}' is not known here" >&2
    exit 1
  fi
  if ! git diff --quiet "$DEPLOYED" "$REF" -- src/nfr/persistence/models.py src/nfr/persistence/db.py; then
    echo "CODE_ONLY refused: the database definition changed since $DEPLOYED; use the full deploy" >&2
    exit 1
  fi
fi

git archive "$REF" | tar -x -C "$RELEASE"
echo "$COMMIT" > "$RELEASE/DEPLOYED_COMMIT"
echo "deploying $COMMIT ($REF) -> $HOST:$ROOT [$SERVICES] ($MODE)"

if [ "$MODE" = code-only ]; then
  mark running
  MARKED=1
  "${SSH[@]}" "set -e; cd $ROOT; T=\$(date -u +%Y%m%dT%H%M%SZ); mkdir -p backups
    tar czf backups/source-pre-$COMMIT-\$T.tar.gz --exclude=./data --exclude=./backups --exclude=./secrets --exclude=./.env .
    echo source backup \$T: previous \$(cat DEPLOYED_COMMIT 2>/dev/null || echo unknown)
    ls -1t backups/source-pre-*.tar.gz 2>/dev/null | tail -n +$((KEEP_BACKUPS + 1)) | xargs -r rm -f --"
  rsync -a -e "ssh -i $KEY" --exclude data --exclude secrets --exclude .env --exclude backups \
    "$RELEASE/" "$HOST:$ROOT/"
  # Build while the old containers keep serving; then swap the API at once and the runner
  # only while it is idle between cycles (never mid-cycle).
  "${SSH[@]}" "set -e; cd $ROOT
    $COMPOSE build $SERVICES 2>&1
    for service in $SERVICES; do
      if [ \$service = runner ]; then
        status() { python3 -c \"import json;print(json.load(open('data/runner/live/heartbeat.json'))['status'])\"; }
        for i in \$(seq 1 75); do [ \"\$(status)\" = waiting_interval ] && break; sleep 1; done
      fi
      $COMPOSE up -d --no-deps \$service 2>&1
    done
    install -m 0644 deploy/cron-sillysportsdash /etc/cron.d/sillysportsdash
    docker builder prune -f --keep-storage 2GB >/dev/null 2>&1 || true"
  "${SSH[@]}" "$VERIFY"
  echo "deployed $COMMIT (code-only; real money untouched)"
  exit 0
fi

mark running
MARKED=1

# Real money off, then stop the writers once the runner is idle between cycles
# (docs/SERVER_OPERATIONS.md §6). A failed disarm aborts the deploy before anything stops.
"${SSH[@]}" "set -e; cd $ROOT
  if [ -n \"\$($COMPOSE ps -q --status running executor)\" ]; then
    $COMPOSE exec -T executor kalshi-research live-disarm --reason deploy
  fi
  status() { python3 -c \"import json;print(json.load(open('data/runner/live/heartbeat.json'))['status'])\"; }
  for i in \$(seq 1 75); do [ \"\$(status)\" = waiting_interval ] && break; sleep 4; done
  $COMPOSE stop executor runner"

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
  $COMPOSE up -d --build $SERVICES 2>&1
  # Services outside SERVICES were stopped for the backup: start them on their current images.
  $COMPOSE start executor runner 2>&1
  install -m 0644 deploy/cron-sillysportsdash /etc/cron.d/sillysportsdash
  # Bound the Docker build cache each deploy adds to (owner-approved cleanup, 2026-12-01).
  docker builder prune -f --keep-storage 2GB >/dev/null 2>&1 || true"
"${SSH[@]}" "$VERIFY"
echo "deployed $COMMIT"
