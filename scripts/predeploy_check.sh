#!/usr/bin/env bash
# Quality gate for the live bot map. Must pass before a first deploy.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
SCRIPTS="$ROOT/scripts"
FIXTURES="$ROOT/tests/fixtures"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/bot-map-predeploy.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

fail=0
pass=0

ok() { echo "OK  $*"; pass=$((pass + 1)); }
bad() { echo "FAIL $*" >&2; fail=$((fail + 1)); }

need_file() {
  if [[ -f "$1" ]]; then
    ok "exists $1"
  else
    bad "missing $1"
  fi
}

echo "== required files =="
for f in \
  clusters.json published_projects.json projects.json refresh.sh \
  scripts/generate.py scripts/feed_schema.py scripts/predeploy_check.sh \
  scripts/seed_published_projects.py \
  public/index.html public/list.html public/constellation.html \
  public/config.js public/robots.txt \
  public/common.js public/map.js public/list.js public/constellation.js \
  public/styles.css
do
  need_file "$f"
done

echo "== syntax =="
for f in scripts/generate.py scripts/feed_schema.py scripts/seed_published_projects.py; do
  if python3 -m py_compile "$f"; then
    ok "py_compile $f"
  else
    bad "py_compile $f"
  fi
done
for f in refresh.sh scripts/predeploy_check.sh; do
  if bash -n "$f"; then
    ok "bash -n $f"
  else
    bad "bash -n $f"
  fi
done

echo "== config and privacy headers =="
if grep -q 'window.FEED_URL = "status.json"' public/config.js \
   && grep -q 'DISPLAY_TZ: "Asia/Shanghai"' public/config.js \
   && grep -q 'BOT_MAP_TZ = "Asia/Shanghai"' public/config.js; then
  ok "config.js FEED_URL and Asia/Shanghai tz"
else
  bad "config.js missing FEED_URL=status.json or Asia/Shanghai"
fi

if grep -q 'Disallow: /' public/robots.txt; then
  ok "robots.txt disallows crawlers"
else
  bad "robots.txt should Disallow: /"
fi

for page in public/index.html public/list.html public/constellation.html; do
  if grep -q 'noindex' "$page"; then
    ok "$page has noindex"
  else
    bad "$page missing noindex"
  fi
  # Pages are served from a project subpath; links must be relative.
  if grep -E 'href="/|src="/' "$page"; then
    bad "$page has root-absolute href/src (breaks GitHub Pages subpath)"
  else
    ok "$page uses relative asset URLs"
  fi
done

echo "== allowlist is empty =="
python3 - << 'PY'
import json, sys
from pathlib import Path
root = Path("." )
for name in ("published_projects.json", "projects.json"):
    data = json.loads((root / name).read_text())
    items = data.get("projects") if isinstance(data, dict) else data
    if items != []:
        print(f"{name} is not an empty allowlist", file=sys.stderr)
        sys.exit(1)
print("allowlists empty")
PY
ok "published_projects.json and projects.json are empty"

echo "== no tokens in source tree =="
if git ls-files 2>/dev/null | head -1 >/dev/null; then
  SEARCH_LIST=$(git ls-files)
else
  SEARCH_LIST=$(find . -type f ! -path './.git/*' ! -path './state/*' ! -path './__pycache__/*')
fi
if echo "$SEARCH_LIST" | xargs grep -I -E 'BOT_MAP_BLOB_TOKEN\s*=\s*[^[:space:]]+|gho_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}' \
    --exclude-dir=.git --exclude='*.md' >/dev/null 2>&1; then
  # The token *names* may appear in comments/scripts; assigned secrets must not.
  bad "possible secret assignment in source"
else
  ok "no hardcoded token assignments found"
fi

# refresh.sh may mention the env var names; that is fine. Values must not appear.
if grep -R --include='*.env' --include='*.json' --include='*.js' --include='*.html' -E 'gho_|ghp_|vercel_[A-Za-z0-9]{20,}' . \
    --exclude-dir=.git --exclude-dir=state >/dev/null 2>&1; then
  bad "credential-like token found in repo files"
else
  ok "no credential-like tokens in repo files"
fi

echo "== fixture generate + schema gate =="
python3 "$SCRIPTS/tests_predeploy.py" "$TMP" && ok "fixture unit tests" || bad "fixture unit tests"

echo "== fail-closed missing index when BOT_MAP_INDEX_DB is set =="
missing="$TMP/no-such-index.db"
out="$TMP/should-not-exist.json"
if BOT_MAP_INDEX_DB="$missing" python3 "$SCRIPTS/generate.py" \
    --agents-dir "$FIXTURES/agents" \
    --clusters "$FIXTURES/clusters.json" \
    --published-projects "$FIXTURES/published_projects.json" \
    --out "$out" >/dev/null 2>"$TMP/fail-closed.err"; then
  bad "generate.py should fail when BOT_MAP_INDEX_DB is missing"
else
  if [[ -f "$out" ]]; then
    bad "generate.py wrote output after fail-closed index miss"
  else
    ok "generate.py fail-closed on missing BOT_MAP_INDEX_DB"
  fi
fi

echo "== schema rejects leaky feed =="
if python3 "$SCRIPTS/feed_schema.py" "$FIXTURES/leaky_status.json" >/dev/null 2>&1; then
  bad "leaky_status.json should fail the schema gate"
else
  ok "schema gate rejects leaky fixture"
fi

if python3 "$SCRIPTS/feed_schema.py" "$FIXTURES/valid_status.json" >/dev/null 2>&1; then
  ok "schema gate accepts valid fixture"
else
  bad "valid_status.json failed the schema gate"
fi

echo
echo "predeploy_check: $pass passed, $fail failed"
if (( fail > 0 )); then
  exit 1
fi
exit 0
