---
name: verifier-drill
description: Use to test whether the dashboard-verifier agent really catches bugs, by hiding some in throwaway copies. Run after changing the verifier, its checks or the dashboard's layout, or when Yejin asks for a drill.
---

# Verifier drill

A verifier that always says PASS looks the same as one that works. The drill tells them apart. One agent
hides bugs, and another, which isn't told about them, verifies the copies. They must be separate agents:
one that planted a bug already knows where to look.

1. **Make the copies.** Run `uv run python -m scripts.dashboard_check copy` four times. Each prints the
   path of a fresh copy. Bugs go only there, never in the repository or a pushed branch.
2. **Hide the bugs.** Give `bug-planter` three of the four paths. Keep the fourth clean. Keep its report to
   yourself: it's the answer key.
3. **Verify blind.** Start one `dashboard-verifier` for each copy, in a shuffled order. Say only: "Verify the
   dashboard in <path>." Don't mention bugs, a drill or the other copies.
4. **Score.** Compare each report with the answer key.
   - *Caught*: FAIL, and the report describes the planted bug.
   - *Missed*: PASS, or a FAIL for some other reason.
   - *False alarm*: a problem reported in the clean copy that isn't real. If it is real, it's a bug in the
     app itself, so report it separately.
5. **Fix what was missed.** Change the verifier's instructions, or add a check for that *kind* of problem.
   Then plant a different bug of the same kind and verify again. Repeating the same bug proves only that it
   was memorized.
6. **Clean up** with `uv run python -m scripts.dashboard_check stop <folder>`, where the folder is the parent
   of each copy. Record the score in `docs/development/`.

If an agent can't run, for example because of a usage limit, say the drill is incomplete. Don't score a
copy that no agent verified.
