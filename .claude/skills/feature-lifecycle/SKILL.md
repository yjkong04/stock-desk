---
name: feature-lifecycle
description: Use for any non-trivial feature, model change, or multi-file task in stock-desk — orchestrates the full cycle from planning through merged PR, across the specialized agents in .claude/agents/.
---

# Feature Development Lifecycle

This is the reusable workflow for building anything beyond a small, obviously-scoped fix in this
repo. It replaces ad-hoc delegation with a fixed sequence so Yejin always knows what's happening
and why. The orchestrator (the main session) owns every step; specialized agents (`.claude/agents/*.md`)
do the implementation work inside steps 3–5.

## The 8 steps

1. **Requirements and planning** — investigate the codebase, identify dependencies, propose an
   implementation plan (architecture, scope, acceptance criteria). Check `docs/PROJECT_STATUS.md`,
   `docs/architecture.md`, and the relevant spec doc (`docs/application_scope.md`,
   `docs/modeling_methodology.md`, `docs/scoring_methodology.md`, `docs/ui_guidelines.md`,
   `docs/data_sources.md`) before proposing anything — don't assume the repo is empty or that a
   section hasn't already been decided.
2. **Human approval** — present the plan; get Yejin's sign-off on architecture, tradeoffs, scope,
   and acceptance criteria before any implementation starts. Required whenever the task touches
   architecture, data-provider choice, paid services, DB schema, a major new dependency, or
   modeling methodology (full list: CLAUDE.md "Ask before").
3. **Task decomposition** — assign independent tasks to specialized agents with explicit file
   ownership. No two agents touch the same file in the same round; shared interfaces are agreed
   before work starts, not discovered after.
4. **Parallel implementation** — each agent implements its piece, adds tests, and reports
   progress using the handoff-report format already defined at the bottom of its own
   `.claude/agents/<name>.md` file.
5. **Independent QA** — `qa-reviewer` examines the actual diffs (not just whether tests pass),
   tests edge cases, and checks architectural/financial-calculation consistency across the
   agents' combined output.
6. **Integration** — the orchestrator resolves conflicts, integrates changes, and runs the full
   test suite (`pytest -q`). Never assume individually-successful agents produce a working
   combined application — verify the integrated whole. If a user could see any part of the change,
   `dashboard-verifier` must then open the integrated dashboard in a browser and report PASS. Its job
   doesn't overlap step 5: `qa-reviewer` judges the code, `dashboard-verifier` judges the running app.
   A FAIL goes back to step 4, and BLOCKED is not a PASS.
7. **Human review and commit** — Yejin inspects the implementation; the orchestrator commits only
   after that review, following Conventional Commits (see CLAUDE.md). Subagents don't commit
   independently — fragmented history creates conflicting commits.
8. **PR and verification** — open the PR, let CI run, Yejin reviews, merge only once every
   acceptance criterion from step 1/2 is actually satisfied (not just "code was written").

For a trivial, single-file, obviously-scoped change, skip the ceremony and just do the work —
this lifecycle is for anything with real architectural or financial-calculation surface area.

## Live status, reported at every step transition

Surface this table (or equivalent prose) whenever asked for status, and update it as steps
progress — this is what Yejin should be able to see at any point mid-cycle:

| Field | What it shows |
|---|---|
| Agent | Which specialist is working |
| Task | What it is implementing |
| Status | Queued / working / blocked / completed |
| Files | Which files it owns or has changed |
| Progress | What has been accomplished so far |
| Tests | What has passed or failed |
| Git | Branch and commit hash |
| Blockers | What requires Yejin's decision |

## Task briefs (step 3)

Every agent brief must be self-contained — an agent has no access to this conversation's
history. Include: project objective, relevant background, the specific task, relevant files,
existing architecture/interfaces, expected output, constraints, dependencies, testing
requirements, and definition of completion. Point to the relevant doc(s) and `.claude/agents/<name>.md`
rather than re-explaining project context inline.

## File ownership and parallel-work rules (step 3–4)

Only parallelize genuinely independent work. Good: one agent on data ingestion while another
designs a UI page for already-shipped data. Bad: two agents editing the same module, two agents
independently defining the same schema, parallel model development without an agreed feature/
evaluation interface first. Before parallel work starts, write down which files each agent may
touch and which interfaces are shared.

## Development report (steps 6–7)

At the end of the cycle, produce a structured report — see the template and rules in CLAUDE.md's
"Development Reporting" section for the exact format (summary, agents involved, files changed,
implementation details, testing/verification, git activity, outstanding issues, learning notes,
next steps). Never report a test as passed unless it was actually run.

## Where task-specific artifacts live

Put the step-1 implementation plan and the step-6/7 development report for each feature cycle
under `docs/development/<feature-slug>.md` (or `<feature-slug>-plan.md` / `-report.md` if you
want them separate) — not loose in the repo root, not only in chat. This keeps a durable,
greppable record of *why* something was built this way without bloating `docs/PROJECT_STATUS.md`,
which stays a current-state snapshot rather than a history log.
