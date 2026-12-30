# CLAUDE.md — stock-desk

A personal research and prediction dashboard for US stocks. It never trades real money.

## Judgment rules

Read these before changing code or data. Their invariants are binding.

- `.agents/skills/design-principles/SKILL.md`: tradeoffs, defaults, and hard rules on data, leakage,
  investment safety, and secrets.
- `.agents/skills/project-goals/SKILL.md`: mission, priority order, and what counts as done.
- `.agents/skills/empirical-research/SKILL.md`: validating a new metric, model, or data source.

## Layout

- Code lives in `desk/`, not `app.py`. `tests/` has roughly one pytest file per module.
- `docs/`: `application_scope.md`, `architecture.md` (where code belongs), `data_sources.md` (caching, metadata, stale data),
  `modeling_methodology.md` (validation and reproducibility), `scoring_methodology.md`, `ui_guidelines.md`, `roadmap.md`,
  `PROJECT_STATUS.md` (what's built), `decisions/` (why), `development/` (feature plans).
- `.claude/agents/`: specialist roles. After editing one, run `uv run python -m scripts.sync_cursor_agents`.
- `.claude/skills/`: `feature-lifecycle` for anything beyond a small fix; `verifier-drill` tests the verifier.

## Commands

- `uv sync --locked`, then `./run-dashboard.sh`.
- `make check`: pytest and pyright. `.claude/hooks/verify-on-stop.py` runs it after code changes.
- `make ci`: the same check on the exact `HEAD` commit in a clean worktree.
  `.claude/hooks/ci-before-push.py` blocks `git push` until it passes.
- `uv run python scripts/fault_inject_valuation.py`: after changing `desk/valuation.py` or its tests.
- `uv run python -m scripts.dashboard_check run`: automated browser check.

## Working with Yejin

Yejin knows basic Python and intermediate SQL and wants independence. For a new model, technique,
or library, explain what it does, why it's needed, the alternatives and why this one, its limits, and how to verify it.

## Ask before

- A paid service, subscription, or new API key.
- A major architecture change, or a schema change that risks existing data.
- Deleting a lot of code or data.
- An external service with privacy or financial implications.
- A material change to the investment methodology.
- Destructive git: force-push, hard reset, rewriting history.

Routine, reversible work needs no approval.

## Agents, git, and merging

- The main session integrates, commits, and merges. Specialists stay in their files and don't commit.
  In Claude Code, use Opus for the main session and Sonnet for specialists.
- `qa-reviewer` reviews code and never opens the app. `dashboard-verifier` uses the app and never reads code.
- Branches: `feature/`, `fix/`, `docs/`. Conventional Commits, one per independently working change.
- "Commit and push" means commit, push, open a PR, and leave the checkout on an up-to-date `main`.
  One branch and PR per task, reused for follow-ups, deleted after merge.
- Merge or push to `main` only after `dashboard-verifier` reports PASS on that exact commit; anything else means no. Recheck
  if the code changes, including through a merge or rebase. Only the verifier can call a bug "Already on main".
- Agents merge small fixes. New features, "Ask before" items, and changes to `CLAUDE.md`, `.claude/`,
  `.agents/`, or `.cursor/` wait for Yejin's review.
- Docs-only changes skip the verifier. Those agent files aren't docs.
