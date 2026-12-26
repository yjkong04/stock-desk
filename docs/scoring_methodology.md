# Scoring and Investment Evaluation

Composite stock evaluation framework. Owned primarily by the `financial-analyst` agent.

## Category weights (initial research weights, not objectively optimal — configurable)

| Category | Suggested starting weight |
|---|---:|
| Business quality | 25% |
| Growth | 20% |
| Valuation | 20% |
| Financial health | 15% |
| Quantitative outlook | 10% |
| Risk | 10% |

Weights must be configurable, not hardcoded.

## Requirements

- Show individual category scores, not just the composite.
- Explain the metrics contributing to each category score.
- Display missing information explicitly rather than silently dropping it from the average.
- Give no composite when fewer than three of the five categories can be scored. Show the ones that can.
- Normalize metrics appropriately; account for sector differences (a valuation multiple isn't
  comparable across industries without saying so).
- Avoid double-counting highly correlated metrics.
- Distinguish absolute metrics from industry-relative ones.
- **Never let one composite score conceal a serious weakness** — e.g. a company with excellent
  growth but excessive debt must not automatically receive a strong overall assessment. Display
  both strengths and weaknesses alongside the number.

## Current implementation status

See `docs/PROJECT_STATUS.md` and `docs/decisions/0005-composite-scoring.md` for what's actually
built, including which categories exist today and the rationale for deviations from the table
above (e.g. profitability as its own `compute_ratios` output rather than folded into growth).
