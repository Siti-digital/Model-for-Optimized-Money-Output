# Plan: fixing the weaknesses left by the validation study

Source: `evaluation/REPORT.md` (December 2026). Each step below has a test from the study that shows whether it
worked. The full study is re-run after each phase (`evaluation/run_evaluation.py`, `aggregate.py`).

## Root causes (from the code)

| # | Weakness | Cause |
|---|---|---|
| R1 | Same portfolio for 9 of 16 clients; more stocks than advisors | Within a risk level, plans are ranked by certainty-equivalent spending with a risk aversion fixed by the level (`risk.CRRA_BY_LEVEL`). The consensus forecasts give stocks a large premium, so the best plan is nearly always the riskiest candidate in the band. For every moderate client that is 11.8% volatility against the 12.5% cap, with 63% stocks against a 65% maximum. Age, wealth, pension and spending need only move the risk level (`risk.capacity_score`), never the choice inside the band. |
| R2 | Claimed gain not seen on real history | The gain is measured under one set of forecasts treated as certain. It has no allowance for the forecasts being wrong, and the 11 firms behind the consensus disagree. |
| R3 | "Switch" with 0% traded; gain split for only 2 of 16 | The verdict is about the whole plan (investments + retirement choices). The "keep the investments, change only the retirement choices" plan is built only in some cases. |
| R4 | Plan changes with the random futures (B1, B3) | Near-tied plans are separated by simulation noise. |

## Phase 1: clear labels (about 1 day, no change to which plan wins)

1. **Gain split for every client.** Always build the "keep the investments, change only the retirement choices"
   alternative; find why it is missing in 14 of 16 cases. Show the gain split (retirement choices vs investments) in
   every recommendation.
2. **Verdict wording.** When less than 5% is traded, say "keep the investments; change the retirement choices"
   rather than "switch", with the two parts of the gain on separate lines.

*Done when:* B4 reads "keep the investments"; the gain split is shown for 16 of 16; tests pass.

## Phase 2: robust to forecast error and noise (2–3 days)

3. **Test plans against every firm's forecasts.** Score the leading candidates under each of the 11 firms'
   forecasts, which are already in the data. Recommend the plan that does best across firms, using the median and
   the worst firm, rather than under the consensus alone. This stops the riskiest candidate from winning only because
   the consensus is optimistic about stocks.
4. **Settle close calls with more simulation.** When the top two plans tie, re-run just those two with 4× the paths
   on the same random futures. If they still tie, keep the cheaper and closer plan, and label the result "close
   call".

*Done when:*
- B1 and B3 differ by at most 10% across seeds 7, 42 and 1234;
- the claimed gain carries a range across firms;
- the history check (return per unit of risk vs 60/40) is no worse than now.

## Phase 3: personalisation (3–5 days; needs decisions D1–D3)

5. **Place the plan inside the band from the client's own position**, not always at the top:
   - years to retirement (more years: higher in the band);
   - how much of essential spending guaranteed income covers (see D1);
   - how well funded the plan is (success rate at the band's midpoint).
6. **Client-specific risk aversion.** Use the questionnaire's average answer (continuous) instead of the 1–5 level
   bucket. Add a penalty for spending falling below the essential-spending floor (D2).
7. **Respond to the starting holdings.** When candidates are within the tie band, prefer the one closest to what the
   client holds (lower turnover, less tax), extending today's cheapest-switch tie rule.

*Done when:*
- at least 8 distinct portfolios for the 12 moderate test clients;
- the pension case A4 differs from A1;
- every survey case stays within one advisor standard deviation, with a mean |z| of 0.6 or less (now 0.74);
- no risk-limit breach.

## Phase 4: stronger evidence (2–3 days)

8. **Walk-forward history test.** Estimate on data up to year t, hold for five years, repeat. This is out of sample,
   unlike the current single-window check.
9. **More references.**
   - Target-date fund allocations at ages 50 and 65 from the funds' own documents (the earlier web fetches were blocked;
     use the PDFs).
   - The survey's other client variations.
10. **The only true ground truth.** 20–30 anonymised client cases decided by the firm's own advisors, so the engine
    can be scored against real decisions (see D3).

## Decisions needed from you

| | Question | Options |
|---|---|---|
| D1 | A pension or large Social Security: more stocks or fewer? | (a) Theory: guaranteed income is bond-like, so the client can hold *more* stocks. (b) Advisors in the survey hold *fewer* stocks (−4 points). |
| D2 | How strongly to follow advisors? | (a) Use the survey only as a check (recommended). (b) Pull the plan toward the advisor mean. |
| D3 | Can the firm supply advisor-decided cases? | Without them, the client-level choice can be bounded but never proven. |
