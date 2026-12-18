# Dataset: licences and known gaps

Every file here is public and downloadable without a login. Sources and terms per series: `manifest.json`
(sheet `manifest` in `dataset.xlsx`) and `DATA_LICENSES.md` in the repository.

## Third-party content
- `market_monthly.csv`: monthly total returns and trailing dividend yields **derived** from Yahoo Finance adjusted
  close prices (unofficial source, research use). Only derived returns are shared, never raw prices, fund NAVs or
  fund data.
- `fred_monthly.csv`: FRED series. Five are third-party and remain their owners' property: `SP500` (S&P Dow Jones
  Indices) and `NASDAQCOM` (Nasdaq), included as monthly returns only; `VIXCLS` (Cboe); `BAMLC0A0CM` and
  `BAMLH0A0HYM2` (ICE Data Indices), included as month-end values under FRED's terms of use.
- Everything else is US government work (BLS, BEA, Treasury, IRS, SEC EDGAR) in the public domain.

## Known gaps
- `bls_monthly.csv`: 2 blank values (months BLS did not publish).
- `market_monthly.csv`: 80 blank `dividend_yield_ttm` values (funds without 12 months of distributions yet).
- `fund_fees.csv`: `fees_asof` is the month-end of the prospectus date, so 8 rows show a date 1-5 days after `filed`.
- Fields blank in `fund_fees.csv` are fees a fund does not charge (loads, 12b-1, redemption) or did not report.

## Added for the results
- `personas.csv`: the five fictional personas and their documented assumptions.
- `proxy_mapping.csv`: for each product, the fund whose history is used and the stand-in (proxy) used before that
  fund existed; the back-test and crisis replays rely on these.
- `irs_mortality_2026.csv`: the IRS 2026 mortality table (also in `manifest.json`).
