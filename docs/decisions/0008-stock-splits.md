# 0008 — Store prices as traded and derive share counts from recorded splits

**Status**: Implemented; accepted when its pull request is merged.

## Context

The README said the ledger used unadjusted prices, so a split distorted it. That was only half the
problem. Yahoo's `Close` (even with `auto_adjust=False`) and Stooq's close are **already adjusted for
splits**: after a split, the provider restates all earlier prices. Since the nightly job refetches the
last 10 days, a split left the `prices` table with recent rows in new shares and older rows in old
shares, while fills stayed in old shares. Multiplying share counts alone would not have fixed that.

## Decision

1. **Prices are stored as they traded.** `desk/splits.py` multiplies the provider's restated prices back
   up before saving. A 10-for-1 split shows up in `prices` as a real drop from $1,000 to $100.
2. **Splits are facts in their own table**, keyed by `(ticker, ex_date)`, and never applied to stored data.
   Share counts are worked out from fills + splits when needed. That is why rerunning a night can't count a
   split twice, and why fills are never rewritten.
3. **A split takes effect before the open on its ex-date.** A fill on the ex-date is already in new shares;
   a fill the day before is not.
4. **Stored daily values and call scores are recalculated** when a split could have distorted them. They are
   derived numbers, so this is safe to repeat.
5. **Prices that contradict the stored ones are refused.** If overlapping days come back more than 20% off and
   no split is listed, the ticker stays unpriced for the night, with a Run log note.
6. **A newly listed split triggers one full refetch of that ticker on the next run**, in case it had already
   been priced into older rows before it was listed. This repeats until the fetch reaches the first stored day.
7. **A split listed again under a nearby date replaces the recorded one** (same ratio, within 10 days), so a
   corrected date can't count it twice.

## Existing databases

Opening the database adds two empty tables, `splits` and `split_checks`; no existing table is changed.
On the first nightly run, every ticker without a `split_checks` row is fetched again from its first stored
day. That rewrites `prices` as traded, records past splits, and then corrects any affected `equity` and
`outcomes` rows. Fills, proposals, decisions and notes are not touched.

## Alternatives considered

- **Rewrite fills at each split.** Loses what really traded, and a rerun could apply it twice.
- **Keep everything split-adjusted.** Every split would mean rewriting all prices *and* fills.
- **Use `adj_close`.** It also includes dividends, and Stooq rows don't have it.

## Limitations

- If Yahoo never lists a split, that ticker stays unpriced until it is added by hand:
  `INSERT INTO splits VALUES ('TICKER', 'YYYY-MM-DD', new_shares_per_old, 'manual');`
- A fill the old code recorded *at 10am on the very morning of a split* could have used a restated price for
  the previous day. Fills are not rewritten, so such a fill stays as it is.
- An unlisted split smaller than 1.2-for-1 is too small to tell from an ordinary data correction.
- Fractional shares from reverse splits are kept rather than paid out in cash.
- Portfolio decisions already made on distorted values (such as trade sizes) are not replayed.
