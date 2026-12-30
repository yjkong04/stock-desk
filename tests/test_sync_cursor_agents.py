from scripts import sync_cursor_agents as sync


def test_cursor_copy_replaces_claude_only_settings():
    text = "---\nname: a\ndescription: b\ntools: Read, Bash\nmodel: sonnet\n---\n\n# Mission\nmodel: stays\n"
    assert sync.to_cursor(text) == "---\nname: a\ndescription: b\nmodel: inherit\n---\n\n# Mission\nmodel: stays\n"


def test_cursor_agents_match_claude_agents():
    assert sync.expected()
    assert sync.current() == sync.expected(), "Run: uv run python -m scripts.sync_cursor_agents"


def test_claude_code_can_find_every_shared_skill():
    for skill in (sync.ROOT / ".agents" / "skills").iterdir():
        linked = sync.ROOT / ".claude" / "skills" / skill.name / "SKILL.md"
        assert linked.is_file() and linked.resolve() == (skill / "SKILL.md").resolve(), (
            f"Run: ln -s ../../.agents/skills/{skill.name} .claude/skills/{skill.name}")
