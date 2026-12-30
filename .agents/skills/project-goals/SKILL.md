---
name: project-goals
description: Mission, priority order, and verification bars for stock-desk.
---

# Project goals

**Mission.** A personal US-equities research desk — not an automated trading system. Help Yejin discover opportunities, judge business quality and valuation, estimate future performance with honest uncertainty, compare names, and monitor a portfolio so she makes better long-term decisions. Fundamentals over speculation; a bullish model is not the same as a good investment.

**Priority order.** Data correctness → financial-calculation correctness → model validity → interpretability → core functionality → UX → performance → advanced features.

**Verification bars.** Unit tests cover ratios, returns, features, forecasts, portfolio math, backtests, and missing-data paths. `make check` (pytest + pyright) must pass before claiming code is done. A visible UI change is done only after `dashboard-verifier` opens the live app and reports PASS — green tests alone are not enough. Success means Yejin can explain every number and model she sees.
