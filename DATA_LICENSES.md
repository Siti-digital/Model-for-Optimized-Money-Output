# Data sources and licences

| Tier | Source | What we use | Licence / terms | What is redistributed in this repo |
| --- | --- | --- | --- | --- |
| T1 | FRED (Federal Reserve Bank of St. Louis) | Treasury yields (DGS3MO/2/10/30), TIPS (DFII10), breakeven (T10YIE), CPI, ICE BofA OAS, NASDAQCOM, SP500, VIXCLS | FRED terms of use. Third-party series remain the property of their owners: ICE BofA OAS (ICE Data Indices), SP500 (S&P Dow Jones Indices), NASDAQCOM (Nasdaq), VIXCLS (Cboe) | Month-end values; SP500 and NASDAQCOM only as monthly returns (no index levels) |
| T1 | BLS | CPI-U (CUUR0000SA0), rent of primary residence (CUUR0000SEHA) | US public domain | Monthly values |
| T1 | BEA | Real GDP per capita (NIPA T70100), PCE price index (T20804) | US public domain | Annual / monthly values |
| T1 | SEC EDGAR / DERA | Mutual fund ticker map; Mutual Fund Prospectus Risk/Return Summary data sets (fee tables, prospectus returns) | US public domain; SEC fair-access policy for automated access (declared User-Agent, <= 10 requests/s) | Fee table rows for the 35-fund universe |
| T1b | IRS | Notice 2026-65 (417(e) segment rates), Notice 2025-67 (2026 plan limits), Rev. Proc. 2025-32 (2026 brackets), Publication 590-B (Uniform Lifetime Table), Notice 2025-40 (2026 mortality tables) | US public domain | Extracted values and the mortality table; source files pinned by URL + sha256, not committed |
| T1b | CMS | 2026 Medicare Part B premiums and IRMAA tiers | US public domain | Extracted tiers |
| T1b | SSA | 2026 bend points, taxable maximum, COLA | US public domain | Values taken from the maths spec (ssa.gov blocks automated access); marked unverified |
| T2 | Yahoo Finance via yfinance | Price / total-return / dividend history for ^SP500TR, SPY, AGG, TLT, GLD, VNQ, DBC, EFA (gated); anchors ^GSPC, ^TNX | Unofficial; Yahoo's terms allow personal / research use. Index levels belong to their publishers (S&P, Nasdaq, Cboe) | Only derived monthly total returns and trailing dividend yields, labelled `source_tier = unofficial`. Never expense ratios, loads, holdings, fundamentals, fund distributions or mutual fund NAVs |
| T3 | Shiller (Yale), Damodaran (NYU), Ken French (Dartmouth) | CAPE valuation term only, and only with `ENABLE_ACADEMIC=1` | Academic, free for research with attribution | Not used by default |

Notes

- `data/raw/` (raw API responses and daily prices) and `data/official/raw/` (downloaded publications) are gitignored and
  excluded from the Docker image.
- `tests/fixtures/raw/` holds real public-domain responses (Treasury yields, BLS, BEA, SEC) trimmed to 2015+, and
  synthetic stand-ins for every licensed price series. See `tests/fixtures/raw/README.md`.
- `data/processed/` predates this branch and still contains raw Yahoo daily prices, including mutual fund NAVs; see
  `docs/OPEN_QUESTIONS.md` item 9. The engine does not read those files.
- Anything without a source is an assumption in `data/assumptions.json`, marked `is_synthetic` and listed with every
  analysis result.
