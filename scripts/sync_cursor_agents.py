"""Copy the agent definitions in .claude/agents/ to .cursor/agents/, in the form Cursor reads.

Edit .claude/agents/ only, then run: uv run python -m scripts.sync_cursor_agents
A test fails when the copies are out of date.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / ".claude" / "agents"
TARGET = ROOT / ".cursor" / "agents"


def to_cursor(text: str) -> str:
    """Drop the frontmatter Cursor can't use and keep the rest unchanged.

    `tools` is Claude Code only. Cursor's nearest option, `readonly`, would stop agents from running
    tests or the dashboard check. `sonnet` isn't a Cursor model id, so these agents use the parent's model.
    """
    _, frontmatter, body = text.split("---\n", 2)
    kept = [line for line in frontmatter.splitlines() if not line.startswith(("tools:", "model:"))]
    return "\n".join(["---", *kept, "model: inherit", "---", ""]) + body


def expected() -> dict[str, str]:
    return {path.name: to_cursor(path.read_text(encoding="utf-8")) for path in sorted(SOURCE.glob("*.md"))}


def current() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(TARGET.glob("*.md"))}


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    wanted = expected()
    for name in current().keys() - wanted.keys():
        (TARGET / name).unlink()
    for name, text in wanted.items():
        (TARGET / name).write_text(text, encoding="utf-8")
    print(f"Wrote {len(wanted)} agents to .cursor/agents/")


if __name__ == "__main__":
    main()
