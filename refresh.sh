#!/usr/bin/env bash
# One-shot refresh: generate a sanitized feed, copy it into public/ for GitHub
# Pages, and publish only when the payload changed or the last successful
# publish is at least 10 minutes old.
#
# Tokens (BOT_MAP_BLOB_TOKEN, BOT_MAP_BLOB_PUT_URL, GH tokens) are read from
# the environment if present and are never written to the repo.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

STATE_DIR="$ROOT/state"
PUBLIC_DIR="$ROOT/public"
FEED_STATE="$STATE_DIR/status.json"
FEED_PUBLIC="$PUBLIC_DIR/status.json"
PUBLISH_STATE="$STATE_DIR/publish-state.json"
FORCE_WINDOW_SEC="${BOT_MAP_FORCE_PUBLISH_SEC:-600}"

mkdir -p "$STATE_DIR" "$PUBLIC_DIR"

BLOB_TOKEN="${BOT_MAP_BLOB_TOKEN:-}"
BLOB_PUT_URL="${BOT_MAP_BLOB_PUT_URL:-}"

python3 "$ROOT/scripts/generate.py" --out "$FEED_STATE"
python3 "$ROOT/scripts/feed_schema.py" "$FEED_STATE"

fp() {
  python3 -c "
import sys
from pathlib import Path
sys.path.insert(0, str(Path('$ROOT') / 'scripts'))
from feed_schema import load_and_validate, payload_fingerprint
payload, errors = load_and_validate(sys.argv[1])
if errors or payload is None:
    raise SystemExit(1)
print(payload_fingerprint(payload))
" "$1"
}

NEW_FP="$(fp "$FEED_STATE")"
NOW_EPOCH="$(date +%s)"
LAST_FP=""
LAST_AT=0
if [[ -f "$PUBLISH_STATE" ]]; then
  LAST_FP="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('fingerprint') or '')" "$PUBLISH_STATE" 2>/dev/null || true)"
  LAST_AT="$(python3 -c "import json,sys; print(int(json.load(open(sys.argv[1])).get('published_at') or 0))" "$PUBLISH_STATE" 2>/dev/null || echo 0)"
fi

SHOULD_PUBLISH=1
if [[ "$NEW_FP" == "$LAST_FP" && -f "$FEED_PUBLIC" ]]; then
  AGE=$((NOW_EPOCH - LAST_AT))
  if (( AGE < FORCE_WINDOW_SEC )); then
    SHOULD_PUBLISH=0
    echo "skip publish: payload unchanged and last publish ${AGE}s ago (< ${FORCE_WINDOW_SEC}s)" >&2
  fi
fi

if (( SHOULD_PUBLISH == 0 )); then
  exit 0
fi

cp -f "$FEED_STATE" "$FEED_PUBLIC"
python3 "$ROOT/scripts/feed_schema.py" "$FEED_PUBLIC"

write_publish_state() {
  local method="$1"
  python3 -c "
import json, sys
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps({
    'fingerprint': sys.argv[2],
    'published_at': int(sys.argv[3]),
    'method': sys.argv[4],
}, indent=2) + '\n')
" "$PUBLISH_STATE" "$NEW_FP" "$NOW_EPOCH" "$method"
}

if [[ -n "$BLOB_PUT_URL" && -n "$BLOB_TOKEN" ]]; then
  if curl -sS -f -X PUT "$BLOB_PUT_URL" \
      -H "Authorization: Bearer $BLOB_TOKEN" \
      -H "Content-Type: application/json" \
      --data-binary @"$FEED_PUBLIC"; then
    write_publish_state "blob"
    echo "published feed via blob URL" >&2
    exit 0
  else
    echo "blob publish failed; leaving public/status.json in place (fail closed for remote)" >&2
    exit 1
  fi
fi

if [[ "${BOT_MAP_SKIP_GIT_PUBLISH:-}" == "1" ]]; then
  write_publish_state "local"
  echo "updated $FEED_PUBLIC (git publish skipped)" >&2
  exit 0
fi

if git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
   && git -C "$ROOT" remote get-url origin >/dev/null 2>&1; then
  git -C "$ROOT" add -- "public/status.json"
  if git -C "$ROOT" diff --cached --quiet -- "public/status.json"; then
    write_publish_state "local-unchanged"
    echo "public/status.json already matches HEAD; nothing to push" >&2
    exit 0
  fi
  git -C "$ROOT" commit -m "chore: refresh live bot map feed"
  if git -C "$ROOT" push origin HEAD; then
    write_publish_state "github-pages"
    echo "published public/status.json to origin (GitHub Pages)" >&2
  else
    echo "git push failed; public/status.json is updated locally (fail closed for remote)" >&2
    exit 1
  fi
else
  write_publish_state "local"
  echo "updated $FEED_PUBLIC (no git remote configured)" >&2
fi
