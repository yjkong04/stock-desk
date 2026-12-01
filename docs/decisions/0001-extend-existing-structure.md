# 0001 — Extend the existing `stock-desk` structure instead of a new `stock-predictor/` tree

**Status**: Accepted (user confirmed: "extend stockdesk's existin structure").

## Context

`CLAUDE.md` sketched a suggested project layout under a new `stock-predictor/` root, with its
own `app.py`, `pages/`, and `src/` tree. But `stock-desk` already has a working Streamlit shell
(`app.py`, `desk/ui/`), a SQLite cache (`desk/db.py`), a price fetcher with a fallback provider
(`desk/fetch/prices.py`), and reusable calculation modules (`desk/metrics.py`, `desk/signals.py`).

## Decision

Build the research/prediction dashboard inside the existing `desk/` package and `desk/ui/pages/`
structure. New data providers go in `desk/fetch/`; new calculations are pure-function modules
under `desk/`; new pages follow the existing `render(conn, now)` module pattern.

## Alternatives considered

- **A parallel `stock-predictor/` tree, as literally suggested in `CLAUDE.md`.** Rejected: would
  duplicate the Streamlit shell, the SQLite cache, the localhost-binding guard, and the price
  fetcher for no benefit, and would need its own test harness and theme.

## Consequences

- `CLAUDE.md`'s suggested directory tree (§7) is a reference for *what kinds of modules exist*,
  not a literal structure to create. `docs/architecture.md` documents the real structure.
- Agent definitions (`.claude/agents/*.md`) point to real existing files, not the hypothetical
  `stock-predictor/src/` paths.
