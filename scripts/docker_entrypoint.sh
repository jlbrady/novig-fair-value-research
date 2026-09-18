#!/usr/bin/env sh
# Container entrypoint for the read API: create/upgrade the schema, then serve.
#
# DATABASE_URL and API_ALLOWED_ORIGINS come from the environment; nothing is hard-coded.
set -eu

python /app/scripts/init_db.py
exec python -m uvicorn nfr.api.app:create_app --factory \
  --host 0.0.0.0 --port "${PORT:-8000}" --log-level "${LOG_LEVEL:-info}"
