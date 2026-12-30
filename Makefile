.PHONY: check ci

# Local gate matching CI (.github/workflows/checks.yml): pytest + pyright via uv.
check:
	./scripts/check.sh

# The same gate on the exact HEAD commit in a clean worktree. Required before an agent pushes.
ci:
	./scripts/ci.sh
