#!/bin/sh
# Check the exact commit at HEAD in a fresh temporary worktree, then record it in .git/ci-passed.
# Uncommitted edits, untracked files and .env are left behind, so the result covers only what a
# push would send. .claude/hooks/ci-before-push.py refuses `git push` until HEAD matches that record.
set -eu

if [ "$#" -gt 0 ]; then
    # scripts/check.sh would pass these to pytest, and a filtered run must not count as a pass.
    echo "ci: takes no arguments; it always runs the full check" >&2
    exit 2
fi

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
cd "$ROOT"

# Set when git itself calls a script. They would point git in the worktree back at this checkout.
# shellcheck disable=SC2046
unset $(git rev-parse --local-env-vars)

sha=$(git rev-parse --verify 'HEAD^{commit}')
# .git/ci-passed in a normal checkout. A linked worktree, where .git is a file, gets its own.
passed_file=$(git rev-parse --git-path ci-passed)
case "$passed_file" in
    /*) ;;
    *) passed_file="$ROOT/$passed_file" ;;
esac

if [ -f "$passed_file" ] && [ "$(cat "$passed_file")" = "$sha" ]; then
    echo "ci: $sha already passed; skipping"
    exit 0
fi

if [ -n "$(git status --porcelain)" ]; then
    echo "ci: uncommitted changes are ignored; checking commit $sha only" >&2
fi

tmp=$(mktemp -d "${TMPDIR:-/tmp}/stock-desk-ci.XXXXXX")
tmp=$(CDPATH= cd -- "$tmp" && pwd -P)
worktree="$tmp/worktree"

cleanup() {
    cd "$ROOT"
    rm -f "$passed_file.$$"
    if ! git worktree remove --force "$worktree" >/dev/null 2>&1; then
        rm -rf "$tmp"
        git worktree prune
    fi
    rm -rf "$tmp"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

echo "ci: checking $sha in a clean worktree"
git worktree add --quiet --detach "$worktree" "$sha"
cd "$worktree"

if [ -e .env ] || [ -L .env ]; then
    echo "ci: .env is committed in $sha. Remove it from git; it holds secrets." >&2
    exit 1
fi
if [ ! -x ./scripts/check.sh ]; then
    echo "ci: ./scripts/check.sh is missing or not executable in $sha" >&2
    exit 1
fi

# Settings from the caller's shell that could load other code, narrow the tests or reuse another env.
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV PYTEST_ADDOPTS PYTEST_PLUGINS
unset UV_PROJECT UV_PROJECT_ENVIRONMENT UV_WORKING_DIR UV_FROZEN UV_NO_SYNC UV_NO_DEV \
    UV_NO_DEFAULT_GROUPS UV_NO_GROUP

if ! command -v uv >/dev/null 2>&1; then
    PATH="$PATH:${HOME:-}/.local/bin:/opt/homebrew/bin:/usr/local/bin"
fi
# Build the env from the committed uv.lock, as GitHub does. uv links packages from its shared
# cache, so this takes about a second. Without uv, check.sh reports what is missing.
if [ -f uv.lock ] && command -v uv >/dev/null 2>&1; then
    uv sync --locked --quiet
fi

./scripts/check.sh

# Record the commit that was checked, even if HEAD moved meanwhile. mv keeps the write atomic.
echo "$sha" >"$passed_file.$$"
mv -f "$passed_file.$$" "$passed_file"
echo "ci: $sha passed"
