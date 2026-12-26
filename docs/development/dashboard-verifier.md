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

## Check of the ten-page redesign (PR 12), 2026-12-24

One verifier run, with no planted bugs. Verdict: FAIL, for one real bug on Play. A Yes or No chosen for one
stock, but not locked in, moved to the next stock if the first was decided in another window. One more click
would have locked in a pick nobody chose. PR 16 fixes it. The routine checks now repeat those steps: they pass
all 124 on PR 16, and fail only that one on main without it.

## Second check of the ten pages, 2026-12-26

Verdict: FAIL, because Research notes saved from an older window silently replaced newer ones, and a draft
looked like a saved note. Both are fixed, with repeated axis labels, raw field names in the Trend menu, wrong
help text, BRK.B and BRK-B counting as two companies, and a More menu that stayed open. The routine checks
now cover the notes and the menu, and fail on the version from before the fixes.

## Found in the real app

Reported by the verifier. None are fixed in this change:

- Research, and the valuation score: Price/Sales, Price/Earnings and Price/Free cash flow divided by the
  latest *quarter*. Fixed in PR 14, and the routine checks now include the three correct figures.
- Research: the trend chart's "Trailing twelve months" option skips the fourth quarter, which companies don't
  file separately.
- Research: a stock with only price data can score 94.7 out of 100, with no warning beside the number.
  Fixed: it takes three of the five categories to get an overall score.
- Play, at phone width: Yes or No in the list of open calls only colors the button. The ticket is off screen.
- Screening: "Add to watchlist" says it added a stock that was already followed.
- Models: the footnote discusses both models' accuracy even when neither has a scored prediction.
- Small: BRVO's average cost shows as $50.03 and its trade as $50.02 (both round $50.025). Fixed: both show $50.02.

## Limits

- The made-up data has one company with financial statements, so sector comparisons are barely tested.
- `universe_refresh.py` and the nightly job's fetching aren't run. The browser check doesn't run on GitHub.
- The routine checks know the names of sections and buttons, so a redesign must update `checks.py`.
