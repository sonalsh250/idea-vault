#!/usr/bin/env bash
# Print "true" if a Render service must be deployed to reach <sha>, else "false".
#
#   needs-deploy.sh <health-url> <service-dir> <sha>
#
# "false" only when the service already runs <sha>, or runs an older commit and
# nothing under <service-dir> changed between that commit and <sha>. Anything we
# cannot prove (service unreachable, no commit reported, unknown or unrelated
# commit) means "true": deploying the same code again is harmless.
# Needs the full git history (actions/checkout with fetch-depth: 0).
set -uo pipefail

url=$1 dir=$2 sha=$3

# Free Render services sleep when idle; the first request can take a minute.
live=$(curl -fsS --max-time 90 --retry 2 --retry-all-errors "$url" 2>/dev/null \
  | jq -r '.commit // "unknown"' 2>/dev/null) || live="unreachable"
[[ -n $live ]] || live="unreachable"

if [[ $live == "$sha" ]]; then
  echo "$url already runs $sha" >&2
  echo false
elif [[ $live =~ ^[0-9a-f]{40}$ ]] \
  && git merge-base --is-ancestor "$live" "$sha" 2>/dev/null \
  && git diff --quiet "$live" "$sha" -- "$dir"; then
  echo "$url runs $live; nothing in $dir/ changed since" >&2
  echo false
else
  echo "$url reports '$live'; $dir/ needs $sha" >&2
  echo true
fi
