---
name: empirical-research
description: Validate new ideas, metrics, and data sources with primary sources and falsifying prototypes.
---

# Empirical research

Before building a new metric, model, data source, or methodology change: check a primary source (filings, provider docs, academic definition, or an existing decision record) — don't trust secondary summaries alone.

Write the smallest falsifying prototype first: compute the number on a known ticker/period by hand or with a throwaway script, then confirm the dashboard path matches. Prefer a failing test that encodes the expected figure over a narrative claim.

Reject ideas that can't survive a counterexample (lookahead, silent fills, in-sample-only "wins"). Record what you tried and what failed in `docs/` so the next agent doesn't rediscover the same dead end. Ship only what out-of-sample evidence supports; delete approaches with zero lift.
