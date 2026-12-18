# Design decisions (feat/math-integration)

Choices made while integrating the maths spec (`Valuation and Risk Mathematics for the LPL Engine.md`) into the
engine. Each says what was chosen and why.

## Compatibility

1. **Every new feature is opt-in.** With default settings and seed 42 the engine reproduces
   `tests/golden/baseline.json` (written before any change) to 1e-9; `tests/test_golden.py` enforces it.
2. **`data/products.json` is not edited.** Replacing its placeholder returns with CMA output would change the default
   run. Instead `cma_mode="simple"|"advanced"` replaces `expected_return`, `volatility` and the product `source` text at
   load time (`src/cma.py`), and the correlation matrix comes from the CMA covariance. New products for the extra
   personas live in `data/products_reference.json` for the same reason (the optimizer searches every product in a file).
3. **Persona extensions sit on `persona.options`**, outside the dataclass, so `asdict(persona)` in the trace is unchanged.
4. `src/main.py` now writes its trace to `results/trace.json`; `results/results.json` is the submission deliverable.

## Data

5. **Snapshots only at runtime.** The server reads `data/snapshots/`, `data/official/` and `data/assumptions.json`;
   only `scripts/refresh_data.py`, `fetch_official.py` and `build_official.py` touch the network.
6. **Yahoo gate anchors are scoped to the series they validate.** ^GSPC vs FRED SP500 validates the S&P family,
   ^IXIC vs NASDAQCOM the Nasdaq family, and ^GSPC + ^TNX vs DGS10 the feed as a whole. A failing Nasdaq anchor
   therefore rejects QQQ and ^IXIC but not AGG or GLD.
7. **^TNX scale.** The brief compares ^TNX/10 with DGS10; Yahoo now quotes ^TNX in percent (median difference
   4.83 pp with /10, 0.000 pp without). The gate tests both scalings and records which it used; the 0.05 pp threshold
   is unchanged. Logged in `OPEN_QUESTIONS.md`.
8. **Nasdaq proxy from T1 data.** QQQ/^IXIC failed the gate (daily-return correlation 0.9945 < 0.999, driven by about
   550 days in 2003-04 where Yahoo's ^IXIC closes differ from Nasdaq's official close). The Nasdaq product uses FRED
   NASDAQCOM monthly price returns plus an assumed 0.7% dividend yield (`nasdaq_dividend_yield`, is_synthetic).
9. **Licensed index levels are not redistributed.** FRED SP500 and NASDAQCOM are stored as monthly returns, Yahoo
   series as monthly total returns and trailing dividend yields; raw daily prices stay in gitignored `data/raw/`.
   Test fixtures replace every licensed price series with deterministic synthetic data.
10. **Mortality comes from the IRS 2026 static tables** (Notice 2025-40 appendix: male, female and unisex q_x, ages
    0-120), which are also the tables 417(e) lump sums must use. SSA's period life table refuses automated access.
11. **SEC fee data:** the newest filed fee table per share class from the last 8 DERA risk/return releases (one
    release only covers that quarter's filers). The prospectus after-tax returns give each fund's tax-cost ratio, so
    distribution tax drag comes from SEC, not from Yahoo.

## Maths

12. **CMA conventions.** Simple: arithmetic mean of monthly total returns x 12, data to 2017-12-31 (spec 1.1, 1.4).
    Advanced: Grinold-Kroner / yield / Gordon outputs are treated as compound expectations and converted to the
    arithmetic mean the simulator draws: mu = g + sigma^2 / 2. Bond expected default loss = OAS x LGD x corporate
    share of an aggregate fund (the brief's "spread x LGD"). Crypto has no point forecast: simulated at the T-bill rate,
    with the range reported.
13. **Covariance.** Ledoit-Wolf on standardised returns (shrinks correlations), volatilities from each series' own
    history; short series use pairwise correlations shrunk with the LW intensity; constant series (fixed annuities)
    get zero volatility and an independent correlation row.
14. **Scenario mean-matching.** Monthly models are compounded to annual returns, then each product's mean annual
    return is shifted to the CMA's arithmetic mean exactly (an additive shift keeps the shape). The `normal` model is
    the engine's original draw, bit for bit.
15. **Per-path inflation** (AR(1) on BLS CPI-U, mean = T10YIE) deflates balances and indexes thresholds per path when a
    ScenarioSet carries it. COLA pensions still use the persona's inflation.
16. **Certainty-equivalent spending.** With a fixed spending rule, CRRA CE of yearly consumption is the same for
    every plan that never runs out. The decision uses each path's spending capacity, (real spending met + after-tax
    real wealth at the horizon) / retirement years, and takes its CRRA certainty equivalent. gamma: 5 / 3 / 2 for
    volatility limits up to 8% / 12% / above, or `options.crra_gamma`.
17. **Decision rule (spec 5.5).** A model votes "switch" when the median net benefit is positive at the retirement
    age and at the horizon. Switch needs >= 80% of models, median CE gain >= 2%, ruin not higher in any model (one
    Monte Carlo standard error of tolerance, so noise cannot decide), and the evaluator's hard limits. Partial = the
    full plan fails but some accounts pass the same tests when moved on their own (per-holding granularity is the
    product within an account). Sensitivity re-runs the test on the normal model, one input at a time.
18. **Switching cost of the legacy engine vs funds.py.** The engine (unchanged, golden) taxes the realised gain before
    deducting the exit charge; `funds.switching_cost` deducts the charge first and picks lots (long-term first,
    highest basis first). For the reference persona's S&P fund the engine is $121 more conservative.
19. **Spec 3.7 worked example** is reproduced exactly ($10,098.50) with 15% federal LTCG + 9.3% California and no
    NIIT, which is how the source must have computed it.
20. **Withdrawal rules** set the portfolio withdrawal; spending = withdrawal + Social Security + pension, grossed up
    for tax by the engine. IRMAA (opt-in) adds the CMS 2026 Part B surcharge from 65 on MAGI two years earlier; CMS
    thresholds are inflation-indexed, so they are constant in real terms.
21. **Roth conversion now** is taxed as ordinary income in year 1; tax is paid from the taxable account, and while
    working any remainder is assumed paid from wages (no penalty because nothing is withheld from the IRA).
22. **Mean-CVaR MILP.** Buy-and-hold real wealth over max(10, years to retirement) years is linear in the holdings, so
    the Rockafellar-Uryasev programme is exact for that horizon. Proceeds stay inside their account (no transfers
    between account types). Added constraints: persona commodity / gold / single caps, no product above 50% of the
    portfolio, equity no higher than the playbook band for the age. lambda = max(1, gamma - 1). Its plan is one more
    candidate: the engine and the decision rule judge it like every other.
23. **Back-test.** Constant-mix monthly rebalancing, expense ratio and advisory fee monthly, a tax drag on the taxable
    account's income, switching costs on day one, after-tax liquidation at the end. The firm CI is re-formed at each
    window start from earlier data only (no look-ahead) and blended with T-bills to the persona's volatility limit. A
    product with no history that is identical in CI and PI is set aside and disclosed (e.g. the alternatives sleeve).
24. **No hmmlearn.** The two-state regime model is a small numpy Baum-Welch (no extra dependency in the image). `arch`
    fits GARCH; if it is unavailable the documented default parameters are used.
25. **Memory.** Cross-model scoring is limited to the CI, the top 5, the MILP plan and the client's proposal. The API
    forces a coarser grid (step 0.25) when a persona has more than four core products.
