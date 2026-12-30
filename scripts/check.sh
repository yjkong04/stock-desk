#!/bin/sh
# Same gate locally and in spirit as CI: lockfile env, pytest, then pyright.
# Fail closed if a required tool is missing or pytest collects/runs nothing.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
cd "$ROOT"

# Exit 127 means a required tool is missing. make reports every failed recipe as exit 2,
# so also write the message to $CHECK_MISSING_TOOL_FILE when the caller (the Stop hook) sets it.
missing_tool() {
    echo "$1" >&2
    if [ -n "${CHECK_MISSING_TOOL_FILE:-}" ]; then
        echo "$1" >"$CHECK_MISSING_TOOL_FILE"
    fi
    exit 127
}

if ! command -v uv >/dev/null 2>&1; then
    # Hooks started by a desktop app can miss the folders where uv is usually installed.
    PATH="$PATH:${HOME:-}/.local/bin:/opt/homebrew/bin:/usr/local/bin"
fi
if ! command -v uv >/dev/null 2>&1; then
    missing_tool "uv is required (https://docs.astral.sh/uv/). Install it, then rerun make check."
fi

# Match CI: install the locked env before --no-sync pytest/pyright. A venv that
# predates a new dependency (e.g. psycopg) would otherwise pass tests that mock
# it and then fail pyright with reportMissingImports.
if [ -f uv.lock ]; then
    uv sync --locked
fi

# Confirm both tools exist in the project env before spending time on tests.
set +e
missing=$(uv run --no-sync sh -c '
    for tool in pytest pyright; do
        command -v "$tool" >/dev/null 2>&1 || echo "$tool"
    done')
probe_code=$?
set -e
if [ "$probe_code" -ne 0 ]; then
    # uv couldn't start. `uv export --frozen` reads pyproject.toml and uv.lock without needing
    # Python, so if it fails too, the config is broken and that is an ordinary check failure.
    uv export --frozen --offline --quiet >/dev/null
    missing_tool "uv could not start the project env (see the error above). Try: uv sync --locked"
fi
if [ -n "$missing" ]; then
    missing_tool "Missing from the project env: $(echo $missing). Install deps with: uv sync --locked"
fi

pytest_log=$(mktemp)
trap 'rm -f "$pytest_log"' EXIT

set +e
# Extra args (e.g. -k filter) forward to pytest so callers can prove the zero-work guard.
uv run --no-sync pytest -q "$@" >"$pytest_log" 2>&1
pytest_code=$?
set -e
cat "$pytest_log"

# Zero-work guard: collecting/running nothing must fail (pytest exit 5, or empty collect).
if [ "$pytest_code" -eq 5 ] \
    || grep -Eq 'collected 0 items|no tests (ran|collected)|0 tests collected' "$pytest_log"; then
    echo "zero-work guard: pytest collected/ran 0 tests — refusing a silent pass" >&2
    exit 1
fi
if [ "$pytest_code" -ne 0 ]; then
    exit "$pytest_code"
fi

uv run --no-sync pyright
