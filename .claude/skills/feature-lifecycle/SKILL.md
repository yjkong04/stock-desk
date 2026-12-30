---
name: feature-lifecycle
description: Use for any non-trivial feature, model change, or multi-file task in stock-desk. Covers the full cycle from planning through verified code on `main`, across the specialized agents in .claude/agents/.
---

# Feature lifecycle

The orchestrator (the main session) owns every step. Specialized agents do the work inside steps 3 and 4.
For a small, obviously-scoped change, skip steps 1–4 and start at step 5.

1. **Plan.** Read `docs/PROJECT_STATUS.md`, `docs/architecture.md` and the spec doc for the area before
   proposing anything. Write the scope, approach and acceptance criteria in `docs/development/<feature>.md`.
2. **Get Yejin's approval** of the plan before building.
3. **Build.** Split the work between agents only where it is independent. No two agents touch the same file,
   and shared interfaces are agreed first. An agent can't see this conversation, so each brief needs: the
   goal, background, files it owns, interfaces, constraints, tests, and what counts as done.
4. **Review the code.** `qa-reviewer` reads the combined diff. Fix what it finds.
5. **Check and commit.** Run `make check` on the combined work. Fix and rerun. After
   three failed tries, stop and tell Yejin what's stuck. Commit on the task's branch, then run `make ci`
   before each push.
6. **Open the PR.** Say what changed, why, and how each acceptance criterion was met.
7. **Verify once.** Make a temporary copy of `main` with `git worktree add --detach <temp folder> origin/main`.
   Give `dashboard-verifier` both folders, the PR's latest commit and `main`, but don't say what you expect it
   to find. Post its report on the PR. On FAIL, fix it, commit and verify the new commit, with the same limit
   of three tries. BLOCKED is not a PASS. Tell Yejin about anything "Already on main".
8. **Merge.** It always takes a PASS on the latest commit and passing CI.
   - *Small fixes:* the agent merges.
   - *New features, anything on CLAUDE.md's "Ask before" list, and changes to `CLAUDE.md`, `.claude/`, `.agents/` or `.cursor/`:*
     Yejin reviews the PR, with the verdict on it, and says when to merge.
9. **Clean up.** Remove the temporary copy, delete the branch and leave the local checkout on an up-to-date `main`. Update
   `docs/PROJECT_STATUS.md` if what's built has changed.

When Yejin asks for status, say which step you're on, who is working on what, what has passed or failed, and
what needs a decision. Never report a check as passed unless it was actually run.
