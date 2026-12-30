# Hosted game Phase 3 — Anthropic API runner + next-session analyst

## Scope

| Piece | Module | Notes |
|---|---|---|
| Messages API runner | `desk/analyst.py` (`run_claude_api`, `default_runner`) | Structured outputs, no tools; injectable HTTP session |
| Runner switch | `STOCK_DESK_CLAUDE_RUNNER=cli\|api` | Default `cli` keeps local `claude -p` unchanged |
| Hosted card analyst | `desk/hosted_analyst.py` | beat / trail / hold vs the S&P 500 by next open |

## Behavior notes

- CLI aliases (`sonnet`, `opus`) map to explicit API model IDs via `STOCK_DESK_ANTHROPIC_MODEL` /
  `STOCK_DESK_ANTHROPIC_OPUS_MODEL`. Defaults are `claude-sonnet-5-6` and `claude-opus-5-6`, Anthropic's
  recommended replacements for the 4.5 models. Anthropic retires old IDs, and requests to a retired ID fail.
- JSON answers use structured outputs (`output_config.format`). The alternative, forcing a tool call, returns
  HTTP 400 on Claude 5.5 and later. The API rejects numeric bounds in a schema, so bounds such as `size_pct`'s
  are sent as a hint and enforced by Pydantic.
- These models always think, and thinking counts toward `STOCK_DESK_ANTHROPIC_MAX_TOKENS` (default 16000).
  Only finished answers are used. `schema_enforcement_failed` is retried; a cut-off or refused answer is not.
- When `allowed_urls` is omitted, citable URLs come from the same bundle fields `bundle.gather` uses.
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
