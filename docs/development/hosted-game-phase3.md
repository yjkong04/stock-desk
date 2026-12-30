# Hosted game Phase 3 — Anthropic API runner + next-session analyst

## Scope

| Piece | Module | Notes |
|---|---|---|
| Messages API runner | `desk/analyst.py` (`run_claude_api`, `default_runner`) | Forced structured tool; injectable HTTP session |
| Runner switch | `STOCK_DESK_CLAUDE_RUNNER=cli\|api` | Default `cli` keeps local `claude -p` unchanged |
| Hosted card analyst | `desk/hosted_analyst.py` | beat / trail / hold vs the S&P 500 by next open |

## Behavior notes

- CLI aliases (`sonnet`, `opus`) map to explicit API model IDs via `STOCK_DESK_ANTHROPIC_MODEL` /
  `STOCK_DESK_ANTHROPIC_OPUS_MODEL`.
- API errors: missing key / 401 / 403 / 400 → `ClaudeError`; 429 / 5xx / 529 / network →
  `TransientClaudeError`. The API key is never echoed in exception text.
- Hosted grounding reuses `unverified_sources` and typed `$`/`%` `ungrounded_numbers` on every call
  (including hold), with one feedback retry before `AnalysisError`.
- User-facing copy always says **S&P 500**, never SPY.

## Acceptance

- Offline unit tests cover API parsing, model mapping, error classes, key scrubbing, runner switch,
  hosted beat/trail/hold, evidence coercion, URL/%/$ grounding, and prompt wording.
- Existing local CLI path, `analyze_ticker`, and prior tests stay green (`make check`, `make ci`).

## Out of scope (later phases)

Hosted frontend, player auth, share cards, wiring Claude picks into settlement persistence.
