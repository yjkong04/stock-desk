.PHONY: check

# Local gate matching CI (.github/workflows/checks.yml): pytest + pyright via uv.
check:
	./scripts/check.sh
