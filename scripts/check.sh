#!/bin/sh
# Same gate locally and in spirit as CI: pytest, then pyright.
# Fail closed if a required tool is missing or pytest collects/runs nothing.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
cd "$ROOT"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is required (https://docs.astral.sh/uv/). Install it, then rerun make check." >&2
    exit 127
fi

# Confirm pyright is available through the project env before spending time on tests.
if ! uv run --no-sync pyright --version >/dev/null 2>&1; then
    echo "pyright is required via uv (dependency-groups.dev). Install deps with: uv sync --locked" >&2
    exit 127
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
