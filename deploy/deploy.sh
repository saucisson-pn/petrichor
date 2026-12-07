#!/usr/bin/env bash
# RB-08: deploy the daily branch to the VPS. Runs as user `deploy` on the VPS,
# invoked from CI over SSH (the agent never runs SSH itself). Idempotent.
set -euo pipefail

REF="${DEPLOY_REF:-daily}"
SHA="${DEPLOY_SHA:-}"
REPO_URL="${PETRICHOR_REPO_URL:-https://github.com/saucisson-pn/petrichor.git}"
APP_DIR="${PETRICHOR_APP_DIR:-/srv/petrichor}"

if [ ! -d "$APP_DIR/.git" ]; then
  git clone "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"
git remote set-url origin "$REPO_URL"
git fetch --quiet origin "$REF"
if [ -n "$SHA" ]; then
  git checkout --quiet "$SHA"
else
  git checkout --quiet "origin/$REF"
fi

docker compose --file docker-compose.prod.yml up --build --detach --wait
# Canary: the loopback health endpoint must answer on the freshly deployed stack.
for _ in $(seq 1 30); do
  if curl --fail --silent --max-time 2 http://127.0.0.1:8080/v1/health > /dev/null; then
    echo "deploy OK: $APP_DIR at ${SHA:-origin/$REF}"
    exit 0
  fi
  sleep 2
done
echo "deploy FAILED: health check did not answer" >&2
exit 1
