#!/usr/bin/env bash
# Wait until a Render service is running the code of a given commit.
#
#   wait-for-deploy.sh <health-url> <service-dir> <sha> [timeout-seconds]
#
# <health-url> must return JSON with a "commit" field (the commit Render deployed).
# Done when either:
#   - the service reports <sha> itself, or
#   - it reports an older commit and nothing under <service-dir> changed between
#     that commit and <sha>. Render's Root Directory setting skips the deploy in
#     that case, so waiting for <sha> would never end.
# Needs the full git history (actions/checkout with fetch-depth: 0).
set -euo pipefail

url=$1 dir=$2 sha=$3 timeout=${4:-1500}
deadline=$((SECONDS + timeout))

while true; do
  # Free Render services sleep when idle; the first request can take a minute.
  live=$(curl -fsS --max-time 90 "$url" 2>/dev/null | jq -r '.commit // "unknown"' 2>/dev/null || echo "unreachable")

  if [[ $live == "$sha" ]]; then
    echo "✓ $url is running $sha"
    exit 0
  fi

  if [[ $live =~ ^[0-9a-f]{40}$ ]] \
    && git merge-base --is-ancestor "$live" "$sha" 2>/dev/null \
    && git diff --quiet "$live" "$sha" -- "$dir"; then
    echo "✓ $url is running $live; nothing in $dir/ changed since, so Render skips this deploy"
    exit 0
  fi

  if ((SECONDS >= deadline)); then
    echo "✗ $url still reports '$live' after ${timeout}s (expected $sha)" >&2
    exit 1
  fi
  echo "… $url reports '$live', waiting for $sha"
  sleep 20
done
