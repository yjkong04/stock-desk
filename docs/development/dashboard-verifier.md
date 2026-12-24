# Dashboard verifier

## What was asked

Check whether an agent opens the dashboard before saying something passes, and test it with bugs planted on
purpose. There was none: `qa-reviewer` reads code, and the automated tests simulate pages without a browser.
The new agent must not overlap with `qa-reviewer`.

## What was built

| Part | Job |
|---|---|
| `dashboard-verifier` | Uses the running app in a browser. Doesn't read the code |
| `bug-planter` | Hides one realistic bug in each throwaway copy |
| `verifier-drill` skill | Runs the two against each other, without telling the verifier |
| `scripts/dashboard_check/` | Makes the copies, the made-up data and the routine browser checks |

## Decisions

- **Two agents, not one that tests itself.** An agent that planted a bug knows where to look.
- **Expected figures don't use the app's code.** `world.py` works them out from raw prices. If it called
  `desk/`, a wrong formula would be wrong on both sides and pass.
- **Playwright** (new, development only) drives the browser. Streamlit's own `AppTest` can't see charts,
  colors, layout or browser errors, and Selenium needs more waiting code for a page that redraws itself.
- **Only Yahoo and the SEC are faked**, at the point where the app calls them. The app's own parsing and maths run.

## Drill, 2026-12-24

Verifiers ran on Sonnet, before the game redesign was merged. The routine checks caught none of these at
the time, so every catch came from the agent looking for itself.

| Copy | Hidden bug | Result |
|---|---|---|
| 1 | Screening shows missing figures as $0 and 0.00% | Caught |
| 2 | A ticker that was removed can't be added back | **Missed** |
| 3 | The portfolio chart's two lines have each other's names | Caught |
| 4 | None (clean copy) | Reported only problems that are in the real app |
| 5, after the fix | Research notes save once, and later edits are lost | Caught |

Copy 2 was missed because the agent did each thing only once. It is now told to do everything a second time.
Copy 5 tests that with a different bug of the same kind. The orchestrating session planted that one itself.

Routine checks were then added for the bugs in copies 1, 2 and 5. Five copies are a small sample: this
shows that the agent can catch bugs, not how often it will.

## Found in the real app

Reported by the verifier and not fixed here:

- **Research, and the valuation score:** Price/Sales, Price/Earnings and Price/Free cash flow divide by the
  latest *quarter*, while the tooltips say annual. With the made-up figures P/E shows 80.00x instead of
  23.5x. The refresh job behind Screening uses the same calculation (`valuation.compute_ratios`).
- Research: a stock with only price data can score 94.7 out of 100, with no warning beside the number.
- Play: the streak counts only 1-week results, by design (`game.streaks`), but the page doesn't say so.
- Portfolio: on the 1W range, every date on the chart's axis appears twice.
- Small: BRVO's price shows as $50.03 and $50.02 in two tables (both round $50.025); trend charts write
  billions as "G"; "Why aren't P/E, P/B, etc. shown?" sits under a P/E that is shown.

## Limits

- The made-up data has one company with financial statements, so sector comparisons are barely tested.
- `universe_refresh.py` and the nightly job's fetching aren't run. The browser check doesn't run on GitHub.
- The routine checks know the names of sections and buttons, so a redesign must update `checks.py`.
