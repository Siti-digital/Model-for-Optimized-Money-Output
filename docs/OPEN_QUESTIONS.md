# Open questions: where the docs, the code and official sources disagree

Each item names the conflict, what the code does now, and what is recommended. Items marked **decision needed**
change results and need the team's sign-off.

1. **Uniform Lifetime Table, ages 90-91 (decision needed).** `src/tax.py` uses 12.1 at 90 and 11.4 at 91 (from the
   playbook, via Capital Group). IRS Publication 590-B Table III, pinned in `data/official/`, says **12.2 and 11.5**;
   every other age 72-105 matches. Fixing it changes RMDs at 90-91 and therefore the golden baseline, so it was left
   as is. Recommendation: correct the two values and re-record `tests/golden/baseline.json`.
2. **Yahoo ^TNX scale.** The brief's gate rule compares ^TNX/10 with DGS10. Yahoo now quotes ^TNX in percent
   (median |^TNX/10 - DGS10| = 4.83 pp; |^TNX - DGS10| = 0.000 pp). The gate tests both and records the scale used.
3. **^IXIC fails the 0.999 rule.** Daily-return correlation with FRED NASDAQCOM is 0.9945 over 1971-2026 (0.99999 in
   the 1990s and 2010s; disagreements cluster in 2003-04). Per the rule, QQQ and ^IXIC are excluded; the Nasdaq product
   uses FRED NASDAQCOM + an assumed dividend yield.
4. **Nasdaq break-even (spec 3.7: "x ~ 1.2-2.6% a year").** With the spec's $10,099 switching cost, a 0.75% vs 1.00%
   fee and a 7% gross return, the extra return needed falls from 2.08% (3 years) to 1.14% (20 years); 5% / 9% gross
   returns give 0.97-2.16%. 2.6% needs a horizon of about 2 years or a higher return assumption. The spec's horizon and
   return are not stated.
5. **Spec 3.7 example omits NIIT.** $10,099 = 1% exit + (gain net of exit) x (15% + 9.3% CA). A client above the NIIT
   threshold would pay 3.8% more on the gain (about $1,500 more). The engine applies NIIT when wages exceed the
   threshold.
6. **SSA values unverified.** ssa.gov returns HTTP 403 to automated requests, so the 2026 bend points (1,286 / 7,749),
   taxable maximum ($184,500) and COLA (2.8%) are taken from the spec (which cites SSA) and flagged
   `verified: false` in `data/official/values.json`. We did not work around the block. Verify by hand.
7. **PBGC maximum guarantee not modelled.** The PBGC page URL tried returned 404; lump-sum-vs-annuity output mentions
   the guarantee only as a caveat.
8. **REIT forward return looks high.** Gordon model = VNQ trailing yield + 10-year BLS rent growth = 10.0% arithmetic
   (about 7.7% compound). Recent rent inflation drives it; a longer rent window or a real-estate valuation term would
   lower it. It matters for the reference persona ($250k in real estate).
9. **Committed processed data on `data-pipeline`.** `data/processed/prices_daily.csv` (14 MB) and
   `prices_monthly.csv` contain raw Yahoo daily prices, including mutual fund NAVs (VFIAX, FCNTX, ...), which the new
   rules forbid (no raw prices of licensed series, no Yahoo NAVs). They were not deleted (team data); recommend removing
   them from the repo and the image. The engine does not read them.
10. **Problem statement 2.3 gaps.** It gives values, fees, rates and exit charges but not ages, state, income,
    spending, account types or cost bases (other than the fund's $10k). The reference persona's assumptions are listed
    in `data/personas/reference_2_3.json` (`options.assumptions`).
11. **417(e) rate month.** The spec quotes September 2026 rates (5.06 / 5.99 / 6.72%), confirmed by IRS Notice 2026-65.
    A plan uses the rates of its own lookback month and stability period; the engine uses the pinned month.
12. **Crypto sleeve.** Bitcoin fails the Yahoo gate (four months beyond +-50% without a split). The alternatives product
    keeps placeholder values (is_synthetic) in every CMA mode, and back-tests set it aside when it is unchanged.
