#!/bin/sh
# Send only reviewed commits from the working branch. No staging, commits or merges.
set -eu
cd "$(git rev-parse --show-toplevel)"
branch='codex/null-cloud'
repo='yzotop/null'
ref="refs/heads/$branch"
stop() { echo "STOP $*" >&2; exit 1; }
clean() { [ -z "$(git status --porcelain --untracked-files=normal)" ] || stop 'Review uncommitted changes first.'; }
[ "$(git symbolic-ref -q HEAD)" = "$ref" ] || stop "Expected $branch"
check_url() {
  case "$1" in
    "https://github.com/$repo"|"https://github.com/$repo.git"|"git@github.com:$repo.git") ;;
    *) stop 'Unexpected origin. Check fetch and push URLs.' ;;
  esac
}
check_url "$(git remote get-url --all origin)"
check_url "$(git remote get-url --push --all origin)"
[ "$(gh api "repos/$repo" --jq '.full_name + " " + .visibility')" = "$repo public" ] || stop 'Check access and visibility.'
clean
git fetch --quiet origin "$ref"
remote=$(git rev-parse FETCH_HEAD)
head=$(git rev-parse HEAD)
git merge-base --is-ancestor "$remote" "$head" || stop 'Remote has other changes. Reconcile first.'
if [ "$remote" != "$head" ]; then
  git diff --check "$remote" "$head"
  python3 scripts/update_reading_time.py --check
  python3 scripts/preflight.py
  python3 scripts/check_links.py
  if [ -z "${SMOKE_CHROMIUM_EXECUTABLE:-}" ] && command -v chromium >/dev/null; then
    SMOKE_CHROMIUM_EXECUTABLE=$(command -v chromium)
    export SMOKE_CHROMIUM_EXECUTABLE
  fi
  python3 scripts/browser_smoke.py
  python3 scripts/generate_sitemap.py
  clean
  [ "$(git rev-parse HEAD)" = "$head" ] || stop 'HEAD changed during tests.'
  [ "$(git symbolic-ref -q HEAD)" = "$ref" ] || stop "Branch changed during tests."
  check_url "$(git remote get-url --push --all origin)"
  git push origin "$head:$ref"
fi
[ "$(git ls-remote --exit-code origin "$ref" | cut -f1)" = "$head" ] || stop 'Remote verification failed.'
printf 'GitHub OK · %s · %s · %s\n' "$repo" "$branch" "$head"
